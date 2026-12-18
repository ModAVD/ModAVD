"""Focused failure-path checks. Run with --work pointing to a new task temp dir."""
import argparse
import contextlib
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

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "scripts"))
sys.path.insert(0, str(HERE))
import checks
import next_source_closure as next_sources
import privacy
import window_source
import release_tools as release

# the ModAVDExtras version of the stand-in checkout (public_repos); ModAVD itself pins none
EXTRAS_V = "0.2.0"

WORK = None
# Stand-ins for the maintainer's private rules (which never enter this repository): made-up names, so this file
# passes the real rules too.
TEST_RULES = {"rules": {"realname": {"pattern": "Qwerzy|Plonkett", "prefixes": ["Qwerzy", "Plonkett"]}}}


WINDOW_COPYING_FIXTURE = b"synthetic complete COPYING, line 1\nline 2\n"


def _window_test_registration(version="0.50.0"):
    # Transport-only fixtures use synthetic content. Stage 0 and sources below
    # instead exercise local Git objects and a version-matched registration.
    lock = release.load(release.WINDOW_SOURCE_LOCK)
    lock.update(release_version=version, qemu_copying_sha256=window_source.digest_lf(WINDOW_COPYING_FIXTURE))
    return {"lock": lock}


def window_fixture_notice(names):
    return ("Library,Binaries using the license\nQt," + " ".join("./" + name for name in sorted(names)) + "\n").encode()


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
                 "tools/pubrel/config/source-projects.txt", "scripts/window_source.py",
                 "scripts/checks.py", "scripts/privacy.py", "scripts/launcher_compat.py", "manifests/window.xml", "patches/BASE.md",
                 "patches/series.json", "tools/build/window-source-lock.json", "tools/build/window-runtime-files.txt"):
        target = fixture / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(release.REPO / name, target)
    manifest = (fixture / "manifests/window.xml").read_bytes()
    lock_path = fixture / "tools/build/window-source-lock.json"
    lock = release.load(lock_path)
    lock.update(release_version="1.0.0", qemu_copying_sha256=window_source.digest_lf(WINDOW_COPYING_FIXTURE))
    lock["manifest_commit"], _ = fixture_commit(source / ".repo/manifests", {"manifests/window.xml": manifest})
    lock["manifest_sha256"] = window_source.digest_lf(manifest)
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
        registered = next(entry for entry in series if entry["dir"] == record["patch_group"])
        family = window_source.PATCH_ROOTS[path]
        if family == "crashpad":
            record["reuse"] = {"from_release": "0.53.0", "no_new_patches": True}
        else:
            record["patch_group"] = f"window/{family}/{lock['release_version']}"
            registered["dir"] = record["patch_group"]
        registered["tree"] = record["tree"]
        (fixture / "patches" / record["patch_group"]).mkdir(parents=True)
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
        patches = sorted((release.REPO / "patches/next/goldfish").glob("*/*.patch"))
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
        for rel in ("bios.bin", "efi-virtio.rom"):
            (engine / "share/qemu" / rel).write_bytes(b"synthetic ROM")
        (engine / "notice.md").write_text("Original license notices\n", encoding="utf-8")
        text, rows = release.next_distribution_notices(root)
        self.assertIn("links FFmpeg and x264 and is distributed as a whole under GPL-2.0-or-later", text)
        self.assertEqual([r[0] for r in rows], ["Windows Next QEMU (FFmpeg and x264 linked)", "SeaBIOS 1.17.0", "iPXE EFI ROMs"])
        self.assertIn("./engine-next/share/qemu/bios.bin", text)
        self.assertIn("./engine-next/share/qemu/efi-virtio.rom", text)
        self.assertNotIn("vgabios-virtio.bin", text)
        notice = (engine / "notice.md").read_text(encoding="utf-8")
        for name, pinned in next_sources.load_lock()["notice_licenses"].items():
            self.assertIn("../../../LICENSES/" + name, notice)
            self.assertEqual(release.sha(license_root / name), pinned["sha256"])
        self.assertIn("Original license notices", notice)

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
        ps = (HERE / "release.ps1").read_text(encoding="utf-8")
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
        """A tiny release tree with its manifest, as assemble leaves it."""
        data = {"build": "mas33", "version": "0.33.0", "upstream": "37.2.10", "min_automas": "5.7.0"}
        release.save(path / "snapshot.json", data)
        tree = path / "release/ModAVD-0.33.0-win-x64"
        (tree / "sdk/emulator").mkdir(parents=True)
        (tree / "sdk/emulator/data").write_bytes(b"correct")
        release.write_manifest(tree, data)
        (path / "removed-files.txt").write_text("excluded\n", encoding="utf-8")
        return tree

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
        release.verify_zip(SimpleNamespace(output=str(path)))
        # A versioned top-level folder would make every MirrorChyan diff a full package.
        for bad in [lambda: self.write_zip(main, tree, "", raw_names={"sdk/emulator/data": "sdk\\emulator/data"}),
                    lambda: self.write_zip(main, tree, "", {"sdk/emulator/data": b"wrong"}),
                    lambda: self.write_zip(main, tree, "ModAVD-0.33.0-win-x64/")]:
            bad()
            with self.assertRaises(ValueError):
                release.verify_zip(SimpleNamespace(output=str(path)))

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

    def engine_artifact(self, root, version="0.50.0", files=None, marker=None, with_marker=True,
                        groups=None, stock_only=False, upstream=None):
        """A small stand-in for the new engine's built ZIP (the emulator/ layer) and its build-next-manifest.json
        (schema 2: each group's head and the upstream commits). Its groups are this checkout's planned next/
        series unless `groups` gives others."""
        files = {"emulator.exe": b"next-emulator", "bin/qemu-system-x86_64.exe": b"next-qemu",
                 "lib/extra.dll": b"extra"} if files is None else dict(files)
        if groups is None:
            groups = [{**g, "replayed": True, "head": "c" * 40} for g in release.next_series()]
        if marker is None:
            base = next((g["base"] for g in groups if g.get("repo") == "hardware/generic/goldfish"), "b" * 40)
            marker = {"version": version, "base_commit": base,
                      "sha256": {n: hashlib.sha256(d).hexdigest() for n, d in files.items() if n in release.ENGINE_MARKER_FILES}}
        entries = dict(files)
        if with_marker:
            entries[release.ENGINE_MARKER] = json.dumps(marker).encode()
        zip_name = "sdk-repo-windows-emulator-developer.zip"
        archive = root / zip_name
        with zipfile.ZipFile(archive, "w") as z:
            for name, data in entries.items():
                z.writestr("emulator/" + name, data)
        if upstream is None:
            upstream = [{"name": "qemu", "path": "third_party/qemu", "commit": self.qemu_base()},
                        {"name": "gfxstream", "path": "hardware/google/gfxstream", "commit": self.gfxstream_base()}]
        manifest = {"schema": 2, "engine": "emu-main-next", "stockOnly": stock_only, "groups": groups,
                    "upstream": upstream,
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
        with mock.patch("urllib.request.urlopen", side_effect=[io.BytesIO(b"oops"), io.BytesIO(b"init")]) as fetch:
            with self.assertRaisesRegex(ValueError, "ksuinit.*SHA-256"):
                release.ksu_input(args, record)
            path = release.ksu_input(args, record)
            self.assertEqual(release.ksu_input(args, record), path)
            self.assertEqual(fetch.call_count, 2)
            self.assertEqual(fetch.call_args.args[0], "https://github.com/tiann/KernelSU/releases/download/v3.3.2/ksuinit-x86_64")
            path.write_bytes(b"bad")
            with self.assertRaisesRegex(ValueError, "ksuinit.*size"):
                release.ksu_input(args, record)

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

    def check_next_ksu_preflight(self, args, expected):
        # Use the actual manager/tag resolution, license files and offline inputs, not a mock of checked_sources.
        args.min_free_gb, args.baseline = 0, args.output
        series = [{"repo": r, "dir": r, "base": "a" * 40, "head": "b" * 40} for r in release.AOSP_REPOS]
        manifest = "".join(f'<project path="{s["repo"]}" revision="{s["head"]}"/>' for s in series)
        release.save(args.snapshot, {"build": args.build, "series": series,
                                     "manifest_xml": f"<manifest>{manifest}</manifest>"})
        with mock.patch.multiple(release, check_sdk_build_id=mock.Mock(), next_engine_info=mock.Mock(),
                                 notes_budget=mock.Mock(return_value=(0, 0)), baseline_sums=mock.Mock(return_value={}),
                                 check_agpl=mock.Mock(), pinned_components=mock.Mock(return_value={}),
                                 component_table=mock.Mock(return_value=([], []))), \
                mock.patch.object(release, "ksu_input", wraps=release.ksu_input) as checked, \
                contextlib.redirect_stdout(io.StringIO()) as output:
            release.preflight(args)
        self.assertIn("Preflight OK", output.getvalue())
        self.assertCountEqual([call.args[1]["name"] for call in checked.call_args_list], expected)

    def test_next_ksu_offline_assembly_snapshot_and_zip(self):
        self.check_next_ksu_package(manager=True)

    def test_next_ksu_three_file_package(self):
        self.check_next_ksu_package(manager=False)

    def test_next_bridge_offline_assembly_snapshot_and_zip(self):
        self.check_next_ksu_package(manager=True, bridge=True)

    def test_next_bridge_requires_two_inputs_and_reserves_engine_path(self):
        for args in (SimpleNamespace(next_bridge_so="a", next_gate_so="b"),
                     SimpleNamespace(next_engine="e", next_bridge_so="a"),
                     SimpleNamespace(next_engine="e", next_gate_so="b")):
            with self.assertRaisesRegex(ValueError, "--next-bridge-so"):
                release.next_bridge_paths(args)
        root = self.folder()
        archive, manifest = self.engine_artifact(root, files={
            "emulator.exe": b"a", "bin/qemu-system-x86_64.exe": b"b", "Bridge-Next/unexpected": b"c"})
        with self.assertRaisesRegex(ValueError, "reserved"):
            release.next_engine_info(archive, manifest, "0.50.0")

    def next_bridge_fixture(self):
        root = self.folder()
        pair = dict(zip(release.NEXT_BRIDGE_NAMES, (b"test shim", b"test gate")))
        args = self.public_repos(root, bridge=pair)
        # Select source commits before adding the bridge-only arguments.
        own = release.public_sources(args)
        args.next_engine = root / "engine.zip"
        args.next_bridge_so, args.next_gate_so = (root / name for name in pair)
        for name, content in pair.items():
            (root / name).write_bytes(content)
        release.select_next_bridge(args, own)
        return root, pair, args, own

    def test_next_bridge_rejects_manager_pin_mismatch(self):
        root, pair, args, own = self.next_bridge_fixture()
        self.assertEqual(set(own["bridge_next"]), set(pair))
        shim, gate = pair
        sums = self.sums_line(shim, b"different shim") + self.sums_line(gate, pair[gate])
        self.commit_files(root / "pub", {release.NEXT_BRIDGE_SUMS: sums.encode()})
        source = {**own["modavd"], "commit": release.git(root / "pub", "rev-parse", "HEAD")}
        with self.assertRaisesRegex(ValueError, "differs from the source pins"):
            release.select_next_bridge(args, {**own, "modavd": source})

    def test_next_bridge_requires_control_in_selected_manager_commit(self):
        root, _, _, own = self.next_bridge_fixture()
        manager = root / "mgr"
        control = "internal/emu/bridge_next_control.go"
        release.git(manager, "rm", "--", control)
        self.commit_files(manager, {}, message="remove bridge control from selected source")
        selected = release.git(manager, "rev-parse", "HEAD")
        (manager / control).write_bytes(b"present only in working tree")
        with self.assertRaisesRegex(ValueError, "matching manager and source pins"):
            release.next_bridge_profile({**own, "manager": {**own["manager"], "commit": selected}})
        self.assertEqual(release.next_bridge_profile(own), own["bridge_next"])

    def test_next_bridge_rejects_undeclared_files_in_package(self):
        tree = self.folder()
        own = {}
        release.check_bundled_bridge(tree, own)
        target = tree / release.NEXT_BRIDGE_DIR
        target.mkdir(parents=True)
        (target / release.NEXT_BRIDGE_NAMES[0]).write_bytes(b"undeclared shim")
        with self.assertRaisesRegex(ValueError, "undeclared package files"):
            release.check_bundled_bridge(tree, own)

    def test_next_bridge_leaves_occupied_destination_untouched(self):
        root, pair, args, own = self.next_bridge_fixture()
        dest = root / "tree"
        target = dest / release.NEXT_BRIDGE_DIR
        target.mkdir(parents=True)
        marker = target / "original.txt"
        marker.write_bytes(b"keep me")
        with self.assertRaisesRegex(ValueError, "occupied destination"):
            release.stage_next_bridge(args, dest, own)
        self.assertEqual({p.name: p.read_bytes() for p in target.iterdir()}, {marker.name: b"keep me"})
        self.assertEqual(list(target.parent.iterdir()), [target])
        for name, content in pair.items():
            self.assertEqual((root / name).read_bytes(), content)


    def check_next_ksu_package(self, *, manager, bridge=False, explicit_opt_out=False):
        root = self.folder()
        expected = {n: b for n, b in NEXT_KSU_BYTES.items() if manager or n != "manager.apk"}
        ko = expected["kernelsu.ko"]
        text = release.bump_next_ksu_pin(next_profile_go(manager=manager), "v0.50.0", NEXT_KSU_FILE,
                                         len(ko), hashlib.sha256(ko).hexdigest())
        pair = dict(zip(release.NEXT_BRIDGE_NAMES, (b"test shim", b"test gate"))) if bridge else {}
        args = self.public_repos(root, profile=text.encode(), bridge=pair)
        args.kernelsu_repo = root / "ksu"
        self.commit_files(args.kernelsu_repo, {"targets.json": next_targets_json(),
                                               "LICENSES/GPL-2.0-only.txt": b"gpl2\n"}, "v0.50.0")
        self.commit_files(args.kernelsu_repo, {"note": b"classic"}, "v3.3.1-a14-6.1")
        self.assertNotIn("kernelsu_next", release.public_sources(args))
        # what release-chain.ps1 asks before packaging: the files to fetch and where the module is built
        with mock.patch("sys.stdout", new_callable=io.StringIO) as printed:
            release.next_ksu_profile_command(args)
        info = json.loads(printed.getvalue())
        self.assertEqual(set(info["profile"]["files"]), set(expected))
        self.assertEqual(info["profile"]["files"]["kernelsu.ko"]["asset"], NEXT_KSU_FILE)
        self.assertEqual((info["module"]["tag"], info["module"]["tagged"]), ("v0.50.0", True))
        # A dirty manager checkout must not override its release tag.
        (Path(args.manager_repo) / release.KERNELSU_PROFILE_FILE).write_bytes(b"wrong")
        args.next_engine, args.next_engine_manifest = self.engine_artifact(root)
        args.no_next_bridge = explicit_opt_out

        if pair:
            args.next_bridge_so, args.next_gate_so = (root / n for n in pair)
            for name, content in pair.items():
                (root / name).write_bytes(content)
            # The tagged manager's pins count, not the working tree.
            (root / "mgr" / release.NEXT_BRIDGE_PROFILE).write_bytes(b"wrong")
            args.next_gate_so.write_bytes(b"bad gate!")
            with self.assertRaisesRegex(ValueError, "wrong size/SHA-256"):
                release.public_sources(args)
            args.next_gate_so.write_bytes(b"test gate")

        def copy_sdk(sdk, dest, version, archive, manifest, series_path):
            engine = release.place_next_engine(archive, manifest, version, dest / "sdk/emulator")
            return [], {"engine_next": engine}

        args.version, args.build = "0.50.0", "0.50.0"
        args.output, args.snapshot, args.sdk = root / "out", root / "input.json", root / "sdk"
        args.kernelsu_next_dir, args.package, args.changelog = root / "offline", root, None
        release.save(args.snapshot, {"build": args.build})
        args.kernelsu_next_dir.mkdir()
        self.notice_tree(root)
        (root / "LICENSES/GPL-3.0.txt").write_bytes(b"gpl3\r\n")
        tree = args.output / "release" / release.package_name(args.version)
        tree.mkdir(parents=True)
        self.notice_tree(tree)
        licenses = {"GPL-2.0-only.txt": hashlib.sha256(b"gpl2\n").hexdigest(),
                    "GPL-3.0.txt": hashlib.sha256(b"gpl3\n").hexdigest()}
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("offline")), \
                mock.patch.dict(release.KSU_LICENSES, licenses), \
                mock.patch.object(release, "read_changelog", return_value=[{"min_automas": "5.9.0-beta.1"}]), \
                mock.patch.object(release, "sdk_upstream", return_value="37.2.10"), \
                mock.patch.object(release, "copy_sdk", copy_sdk), \
                mock.patch.object(release, "copy_pinned_components"):
            for name, blob in expected.items():
                record = info["profile"]["files"][name]
                path = args.kernelsu_next_dir / name
                with self.assertRaisesRegex(FileNotFoundError, name):
                    release.ksu_input(args, record)
                path.write_bytes(blob + b"!")
                with self.assertRaisesRegex(ValueError, name + ".*size"):
                    release.ksu_input(args, record)
                path.write_bytes(b"x" * len(blob))
                with self.assertRaisesRegex(ValueError, name + ".*SHA-256"):
                    release.ksu_input(args, record)
                path.write_bytes(blob)
            args.minor_reason = "新引擎改用 Google Play 正式版系统镜像"
            self.check_next_ksu_preflight(args, expected)
            if not manager:
                # A cache shared with a newer manager may also contain its APK. It is not an input.
                (args.kernelsu_next_dir / "manager.apk").write_bytes(b"unused")
            with contextlib.redirect_stdout(io.StringIO()) as output:
                release.assemble(args)
            snapshot = release.load(args.output / "snapshot.json")
            self.assertEqual(snapshot["minor_reason"], args.minor_reason)
            self.assertIn(args.minor_reason, output.getvalue())
            self.assertNotIn("minor_reason", release.load(args.snapshot))
            own = snapshot["own"]
            self.assertEqual(own["kernelsu"]["file"], KSU_FILE)
            self.assertEqual(own["kernelsu_next_module"]["tag"], "v0.50.0")
            directory = tree / "sdk/emulator/engine-next/kernelsu/3.3.2/android16-6.12"
            self.assertEqual({p.name: p.read_bytes() for p in directory.iterdir()}, expected)
            self.assertEqual(set(own["kernelsu_next"]["files"]), set(expected))
            sources = release.ksu_sources_text(own["kernelsu_next"])
            self.assertEqual("manager.apk" in sources, manager)
            self.assertEqual("/manager/" in sources, manager)
            self.assertFalse((tree / "sdk/kernelsu").exists())
            self.assertEqual((tree / "sdk/emulator/engine-next/emulator.exe").read_bytes(), b"next-emulator")
            manifest = release.load(tree / release.MANIFEST)["files"]
            bridge_dir = tree / release.NEXT_BRIDGE_DIR
            self.assertEqual("bridge_next" in own, bridge)
            self.assertEqual(bridge_dir.is_dir(), bridge)
            for folder in ("LICENSES", "sdk/emulator"):
                for ext in ("txt", "csv"):
                    notice = (tree / folder / f"NOTICE.{ext}").read_text(encoding="utf-8-sig")
                    self.assertEqual("ModAVD Next arm64 execution bridge" in notice, bridge)
            for name, blob in pair.items():
                self.assertEqual((bridge_dir / name).read_bytes(), blob)
                self.assertEqual(own["bridge_next"][name], manifest[f"{release.NEXT_BRIDGE_DIR}/{name}"])
                for folder in ("LICENSES", "sdk/emulator"):
                    for ext in ("txt", "csv"):
                        notice = (tree / folder / f"NOTICE.{ext}").read_text(encoding="utf-8-sig")
                        self.assertIn(f"./engine-next/bridge-next/{name}", notice)
            for name, blob in expected.items():
                record = own["kernelsu_next"]["files"][name]
                self.assertEqual(manifest[(directory / name).relative_to(tree).as_posix()],
                                 {"size": record["size"], "sha256": record["sha256"]})
                self.assertEqual((record["name"], record["size"], record["sha256"]),
                                 (name, len(blob), hashlib.sha256(blob).hexdigest()))
                self.assertEqual(record["tag"], "v0.50.0" if name == "kernelsu.ko" else "v3.3.2")
                self.assertIn(f"/{record['repo']}/releases/download/{record['tag']}/", record["url"])
            for ext in ["txt", "csv"]:
                notice = (tree / f"LICENSES/NOTICE.{ext}").read_text(encoding="utf-8")
                for name in expected:
                    self.assertIn(f"./engine-next/kernelsu/3.3.2/android16-6.12/{name}", notice)
                self.assertEqual("manager.apk" in notice, manager)
                self.assertEqual("tiann/KernelSU/tree/v3.3.2/manager/" in notice, manager)
                for part in ["GPL-2.0-only", "GPL-3.0-or-later",
                             "ModAVD/ModAVDKernelSU/tree/v0.50.0/patches"]:
                    self.assertIn(part, notice)
            archive = args.output / (tree.name + ".zip")
            if pair:
                bad = {**own, "bridge_next": {**pair}}
                with self.assertRaisesRegex(ValueError, "snapshot.json"):
                    release.check_bundled_bridge(tree, bad)
                for name, blob in pair.items():
                    rel = f"{release.NEXT_BRIDGE_DIR}/{name}"
                    self.write_zip(archive, tree, "", override={rel: b"bad!"})
                    with self.assertRaisesRegex(ValueError, name):
                        release.verify_zip(args)
                    (bridge_dir / name).write_bytes(b"damaged")
                    with self.assertRaisesRegex(ValueError, "wrong size/SHA-256"):
                        release.verify_zip(args)
                    (bridge_dir / name).write_bytes(blob)
                extra = bridge_dir / "libmodavd_gate.so"
                extra.write_bytes(b"classic")
                with self.assertRaisesRegex(ValueError, "exactly two"):
                    release.verify_zip(args)
                extra.unlink()
            rel = (directory / "ksuinit").relative_to(tree).as_posix()
            self.write_zip(archive, tree, "", override={rel: b"bad!"})
            with self.assertRaisesRegex(ValueError, "ksuinit"):
                release.verify_zip(args)
            apk = directory / "manager.apk"
            if manager:
                self.write_zip(archive, tree, "", override={apk.relative_to(tree).as_posix(): b"bad-apk"})
                with self.assertRaisesRegex(ValueError, "manager.apk"):
                    release.verify_zip(args)
            else:
                apk.write_bytes(b"extra")
                with self.assertRaisesRegex(ValueError, "manager.apk"):
                    release.check_bundled_ksu(tree, own)
                apk.unlink()
            self.write_zip(archive, tree, "")
            release.verify_zip(args)
            bad = {**own, "kernelsu_next": {**own["kernelsu_next"], "version": "0.0.0"}}
            with self.assertRaisesRegex(ValueError, "snapshot.json"):
                release.check_bundled_ksu(tree, bad)
            (directory / "ksud").write_bytes(b"broken")
            with self.assertRaisesRegex(ValueError, "ksud.*SHA-256"):
                release.verify_zip(args)
            (directory / "ksud").write_bytes(NEXT_KSU_BYTES["ksud"])
            (tree / "LICENSES/GPL-3.0.txt").write_bytes(b"incorrect")
            with self.assertRaisesRegex(ValueError, "GPL-3.0"):
                release.verify_zip(args)
            (tree / "LICENSES/GPL-2.0-only.txt").unlink()
            with self.assertRaisesRegex(FileNotFoundError, "GPL-2.0-only"):
                release.verify_zip(args)

    def test_next_bridge_opt_out_packages_no_next_pair_or_notice(self):
        self.check_next_ksu_package(manager=True, explicit_opt_out=True)

    def test_next_bridge_opt_out_rejects_explicit_payload(self):
        for args in ({"next_bridge_so": "shim.so"},
                     {"next_gate_so": "gate.so"},
                     {"next_bridge_so": "shim.so", "next_gate_so": "gate.so"}):
            with self.subTest(args=args), self.assertRaisesRegex(ValueError, "--no-next-bridge conflicts"):
                release.next_bridge_paths(SimpleNamespace(no_next_bridge=True, next_engine="engine.zip", **args))

    def test_next_bridge_notice_identifies_llvm_directly(self):
        for notice in release.bridge_notices():
            self.assertIn("Apache-2.0 WITH LLVM-exception", notice)
            self.assertIn("https://llvm.org/LICENSE.txt", notice)
            self.assertNotIn("classic bridge", notice)
            self.assertNotIn("resources/modavd", notice)

    def test_optional_groups_absent_or_complete(self):
        root = self.folder()
        sdk, inventory, optional, payload = self.sdk_fixture(root)
        dest = root / "release"
        removed, meta = release.copy_sdk(sdk, dest, "0.50.0", inventory=inventory,
                                         optional_inventory=optional, payload_sums=payload)
        self.assertEqual((removed, meta), ([], {}))
        self.assertEqual(sorted(p.relative_to(dest / "sdk/emulator").as_posix()
                                for p in (dest / "sdk/emulator").rglob("*") if p.is_file()),
                         ["emulator.exe", "lib/x.dll", "resources/modavd/libmodavd_bridge.so"])
        # the window program is an optional group: present, it is copied and recorded
        (sdk / "fishtank.exe").write_bytes(b"window")
        dest = root / "release-window"
        removed, meta = release.copy_sdk(sdk, dest, "0.50.0", inventory=inventory,
                                         optional_inventory=optional, payload_sums=payload)
        self.assertEqual(meta["window"], {"file": "fishtank.exe", "size": 6,
                                          "sha256": hashlib.sha256(b"window").hexdigest()})
        self.assertEqual((dest / "sdk/emulator/fishtank.exe").read_bytes(), b"window")
        # the new engine goes in with its ZIP, and only with it
        archive, manifest = self.engine_artifact(root)
        dest = root / "release-engine"
        removed, meta = release.copy_sdk(sdk, dest, "0.50.0", next_engine=archive, next_engine_manifest=manifest,
                                         inventory=inventory, optional_inventory=optional, payload_sums=payload)
        self.assertEqual(meta["engine_next"]["version"], "0.50.0")
        self.assertTrue((dest / "sdk/emulator/engine-next/emulator.exe").is_file())
        with self.assertRaisesRegex(ValueError, "go together"):
            release.copy_sdk(sdk, root / "release-half", "0.50.0", next_engine=archive,
                             inventory=inventory, optional_inventory=optional, payload_sums=payload)
        self.assertFalse((root / "release-half/sdk/emulator/engine-next").exists())



    def test_independent_window_inventory_matches_pinned_manager_required_files(self):
        contract = release.load(HERE / "fixtures/manager-491-window.json")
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
        removed, meta = release.copy_sdk(sdk, tree, "0.50.0", inventory=inventory, payload_sums=payload)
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
                ({"requested": "1.0.1"}, "source lock is for release"),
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
                                         optional_inventory=optional, payload_sums=payload,
                                         window_input=(archive, producer), window_registration=_window_test_registration())
        self.assertIn("fishtank.exe", removed)
        self.assertTrue((sdk / "fishtank.exe").is_file())
        self.assertFalse((tree / "sdk/emulator/fishtank.exe").exists())
        self.assertEqual(meta["window"], {"file": checks.WINDOW_PATH, **descriptor["files"]["fishtank.exe"]})
        data = {"version": "0.50.0", "build": "0.50.0", "upstream": "37.2.10", "min_automas": "5.9.0-beta.1", **meta}
        release.write_manifest(tree, data)
        self.assertEqual(checks.check_manifest(tree)["window"], meta["window"])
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
            release.verify_zip(SimpleNamespace(output=out))
            release.save(out / "snapshot.json", {**data, "own": {}, "window_runtime": {
                **data["window_runtime"], "manifest_sha256": "1" * 64}})
            with self.assertRaisesRegex(ValueError, "identity differs"):
                release.verify_zip(SimpleNamespace(output=out))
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
                                 PAYLOAD_SUMS=pins, next_shared_checksums=mock.DEFAULT,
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
        gate = authority / "tools/gate/payload.SHA256SUMS.txt"
        gate.parent.mkdir(parents=True)
        shutil.copyfile(release.PAYLOAD_SUMS, gate)

    def test_next_only_input_cli_uses_merged_window_registration(self):
        root = self.folder()
        with self.next_only_fixture(root) as (args, _, registration):
            self.pin_next_only_cli_fixture(args)
            authority = release.REPO
            command = [sys.executable, "-B", "-I", "-X", "utf8", str(authority / "tools/pubrel/release_tools.py"),
                       "next-only-input-check", "--version", args.version, "--baseline", str(args.baseline)]
            for name in ("next_shared_runtime", "next_shared_sources", "prefetch", "next_engine",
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
                      "modavd": {"commit": "f" * 40}}),
                  mock.patch.object(release, "require_window_manager"),
                  mock.patch.object(release, "copy_public_files"),
                  mock.patch.object(release, "copy_pinned_components"),
                  mock.patch.object(release, "stage_next_bridge"),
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
                             {*[n for n in checks.NEXT_SHARED_FILES if "/" not in n], "NOTICE.txt", "NOTICE.csv"})
            self.assertTrue((sdk / checks.NEXT_SHARED_PREFETCH).is_file())
            self.assertNotIn("./emulator.exe", (tree / "LICENSES/NOTICE.txt").read_text(encoding="utf-8"))
            self.write_zip(args.output / (name + ".zip"), tree, "")
            with mock.patch.object(release, "check_bundled_ksu"):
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
            meta = release.place_next_only_sdk(args, dest, args.version, registration, data)
            data.update(version=args.version, upstream=args.version, min_automas=current["min_automas"], **meta)
            sdk = dest / "sdk/emulator"
            release.write_manifest(dest, data)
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
            args.prefetch.write_bytes(b"tampered")
            with self.assertRaisesRegex(ValueError, "prefetch differs"):
                release.copy_next_shared(args)
            args.prefetch.write_bytes(b"fixture prefetch")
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
        command = ["pwsh", "-NoProfile", "-File", str(HERE / "release-chain.ps1"),
                   "-Build", "1.0", "-Version", "1.0.0", "-WorkRoot", str(work)]
        for flags, problem in [
                (["-NextOnly"], "requires -MinUpdater"),
                (["-NextOnly", "-MinUpdater", "0.99.0"], "requires Next engine and window archive pairs"),
                (["-NextOnly", "-MinUpdater", "v0.53.0"], "must be newer than 0.53.0"),
                (["-NextOnly", "-MinUpdater", "1.0.0"], "must be strictly older"),
                (["-NextOnly", "-Sdk", str(root)], "does not use a Classic"),
                (["-Prefetch", str(root / "payload")], "require -NextOnly")]:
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
                                 ("NextSharedSources", "next_shared_sources"), ("Prefetch", "prefetch"),
                                 ("NextEngine", "next_engine"), ("NextEngineManifest", "next_engine_manifest"),
                                 ("WindowArchive", "window_archive"), ("WindowManifest", "window_manifest")):
                command.extend(("-" + flag, str(getattr(args, member))))
            source = ["-WindowSource", str(args.window_source)]
            for extra, metadata, force_nonzero, expected, calls in (
                ([], None, False, "explicit -Version and -WindowSource", 0),
                (source, None, False, "published release lookup failed", 1),
                (source, {**official, "isPrerelease": True}, False, "is a prerelease", 1),
                (source, official, False, "No ManagerRepo:", 1),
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
                    self.assertNotIn("No ManagerRepo:", plain)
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
                                    ({**valid, "version": None}, {}, "explicit numeric release version"),
                                    ({**valid, "next_engine": None}, {}, "checked Next engine"),
                                    (valid, {"window_build": True}, "Do not combine")):
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                release.standalone_window_args(SimpleNamespace(**kw), snapshot)
        self.assertEqual(release.standalone_window_args(SimpleNamespace(**valid), {}), ("zip", "json"))

    def test_optional_group_half_set_is_rejected(self):
        root = self.folder()
        sdk, inventory, optional, payload = self.sdk_fixture(root, window=True)
        optional.write_text('"组","文件","结论"\n"window","fishtank.exe","可以发"\n'
                            '"window","fishtank-helper.dll","可以发"\n', encoding="utf-8-sig")
        with self.assertRaisesRegex(ValueError, "optional group window is incomplete"):
            release.copy_sdk(sdk, root / "release", "0.50.0", inventory=inventory,
                             optional_inventory=optional, payload_sums=payload)
        # a file outside the policy is still an error
        with self.assertRaisesRegex(ValueError, "inventory changed"):
            release.check_inventory({"emulator.exe", "other.exe"}, {"emulator.exe"}, {})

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
            return (f"| 0.49.0（`Pkg.BuildId=0.49.0`） | {built} | {sha256} | next/goldfish/17124834 | "
                    + self.qemu_base() + " | " + self.gfxstream_base() + " |")

        info = release.next_engine_info(archive, manifest, "0.50.0", base_md=self.next_engine_base(root, row(digest)))
        self.assertEqual((info["version"], info["artifact"]["sha256"]), ("0.49.0", digest))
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
        base = self.next_engine_base(root, f"| 0.51.9（`Pkg.BuildId=0.51.9`） | 0.51.9 | {digest} | next/goldfish/17124834 | "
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

    def test_new_engine_series_must_be_the_planned_next_series(self):
        """A correct ZIP hash is not enough: the groups recorded by the build must be patches/series.json's next/ ones."""
        root = self.folder()
        planned = release.next_series()
        for field, value in [("dir", "next/other"), ("repo", "external/qemu"), ("base", "0" * 40),
                             ("patches", int(planned[0]["patches"]) + 1), ("tree", "0" * 40)]:
            groups = [{**g, "replayed": True} for g in planned]
            groups[0][field] = value
            archive, manifest = self.engine_artifact(root, groups=groups)
            with self.assertRaisesRegex(ValueError, "does not match this repository's", msg=field):
                release.next_engine_info(archive, manifest, "0.50.0")
        # a group nobody planned, and a planned group left out
        for groups in (planned + [{**planned[0], "dir": "next/unplanned"}], planned[1:]):
            archive, manifest = self.engine_artifact(root, groups=[{**g, "replayed": True} for g in groups])
            with self.assertRaisesRegex(ValueError, "does not match this repository's"):
                release.next_engine_info(archive, manifest, "0.50.0")

    def test_next_qemu_build_and_legacy_provenance(self):
        """Two separate checkouts, two build heads; the old goldfish-only series still works on its own."""
        root = self.folder()
        (root / "patches").mkdir()
        path = root / "patches/series.json"
        goldfish = {"dir": "next/goldfish/42", "repo": "hardware/generic/goldfish", "base": "a" * 40,
                    "head": "b" * 40, "count": 2, "tree": "c" * 40}
        qemu = {"dir": "next/qemu/42", "repo": "third_party/qemu", "base": "1" * 40,
                "head": "2" * 40, "count": 1, "tree": "3" * 40}
        upstream = [{"name": "qemu", "path": qemu["repo"], "commit": qemu["base"]},
                    {"name": "gfxstream", "path": "hardware/google/gfxstream", "commit": "4" * 40}]
        release.save(path, [goldfish, qemu])
        # Manifest order may differ, as may the head IDs (build and release each run git am).
        groups = [{**g, "replayed": True, "head": head} for g, head in zip(reversed(release.next_series(path)),
                                                                          ["d" * 40, "e" * 40])]
        archive, manifest = self.engine_artifact(root, groups=groups, upstream=upstream)
        args = SimpleNamespace(next_engine_manifest=manifest, repository=root)
        base = self.next_engine_base(root)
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
        for part in ["patches/next/qemu/42/", qemu["base"], groups[0]["head"], qemu["tree"], "next-v0.50.1"]:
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
            self.assertNotIn("next/qemu/", text)
            # Never silently reuse an unpatched legacy build after adding the QEMU series.
            release.save(path, [goldfish, qemu])
            with self.assertRaisesRegex(ValueError, "does not match"):
                release.next_engine_series(args)
            release.save(path, [goldfish])

    def test_next_gfxstream_optional_provenance(self):
        root = self.folder()
        (root / "patches").mkdir()
        path = root / "patches/series.json"
        goldfish = {"dir": "next/goldfish/42", "repo": "hardware/generic/goldfish",
                    "base": "a" * 40, "count": 1, "tree": "b" * 40}
        gfx = {"dir": "next/gfxstream/42", "repo": "hardware/google/gfxstream",
               "base": "c" * 40, "count": 1, "tree": "d" * 40}
        upstream = [{"name": "qemu", "path": "third_party/qemu", "commit": "1" * 40},
                    {"name": "gfxstream", "path": gfx["repo"], "commit": gfx["base"]}]
        release.save(path, [goldfish, gfx])
        groups = [{**g, "replayed": True, "head": "e" * 40} for g in release.next_series(path)]
        archive, manifest = self.engine_artifact(root, groups=groups, upstream=upstream)
        args = SimpleNamespace(next_engine_manifest=manifest, repository=root)
        base = self.next_engine_base(root)
        release.next_engine_series(args)
        info = release.next_engine_info(archive, manifest, "0.50.0", path, base)
        self.assertEqual(release.next_engine_columns(info)[-1], gfx["base"])
        note = release.engine_next_sources_text(info, "0.50.1")
        for part in ("patches/next/gfxstream/42/", "github.com/ModAVD/ModAVDGfxstream",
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

    def test_next_series_rejects_unknown_or_ambiguous_destinations(self):
        path = self.folder() / "series.json"
        valid = {"dir": "next/goldfish/1", "repo": "hardware/generic/goldfish", "base": "a" * 40,
                 "count": 1, "tree": "b" * 40}
        for change, error in [({"dir": "next/other/1", "repo": "third_party/other"}, "unknown next/"),
                              ({"dir": "next/qemu/1"}, "needs repo third_party/qemu"),
                              ({"dir": "next/goldfish/2"}, "multiple next/")]:
            release.save(path, [valid, {**valid, **change}])
            with self.assertRaisesRegex(ValueError, error):
                release.next_series(path)

    def test_next_engine_series_check_alone(self):
        """The release chain's reuse check compares only the build manifest's groups with the plan, without the ZIP."""
        root = self.folder()
        (root / "patches").mkdir()
        row = {"dir": "next/goldfish/1", "repo": "hardware/generic/goldfish", "base": "a" * 40, "count": 5, "tree": "b" * 40}
        release.save(root / "patches/series.json", [{"dir": "qemu/0.50.0", "repo": "external/qemu", "base": "a" * 40,
                                                    "count": 9, "tree": "a" * 40}, row])
        manifest = root / "build-next-manifest.json"
        args = SimpleNamespace(next_engine_manifest=str(manifest), repository=str(root))
        group = {k: row[k] for k in ("dir", "repo", "base", "tree")}
        for groups, ok in [([{**group, "patches": 5, "replayed": True}], True),
                           ([{**group, "patches": 6, "replayed": True}], False),
                           ([{**group, "patches": 5, "tree": "c" * 40, "replayed": True}], False),
                           ([{**group, "patches": 5, "replayed": False}], False),
                           ([], False)]:
            manifest.write_text(json.dumps({"schema": 2, "groups": groups}), encoding="utf-8")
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
        release.save(manifest, {**good, "upstream": [qemu, gfx, other]})
        info = release.next_engine_info(archive, manifest, "0.50.0")
        self.assertEqual([e["name"] for e in info["upstream"]], ["qemu", "gfxstream", "mesa"])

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
        self.assertEqual([e["name"] for e in written["upstream"]], ["qemu", "gfxstream"])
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
                     "patches/next/goldfish/17124834/",
                     "https://github.com/ModAVD/ModAVDGoldfish 的 release/0.50 分支"]:
            self.assertIn(part, text)
        # the goldfish branch is the one the release chain replays (release/<0.N>), never named by the whole version
        self.assertNotIn("release/0.50.0", text)
        self.assertNotIn("还没确定", text)
        self.assertNotIn("还没有随包提供", text)
        # a reuse release names this release's QEMU branch, not the engine's own build
        archive, manifest = self.engine_artifact(root, version="0.49.0")
        base = self.next_engine_base(root, f"| 0.49.0（`Pkg.BuildId=0.49.0`） | 0.49.0 | {release.sha(archive)} | "
                                          "next/goldfish/17124834 | " + self.qemu_base() + " | " + self.gfxstream_base() + " |")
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

    def test_release_notes_with_and_without_the_new_engine(self):
        """With the engine, the notes name it in the component line and say what it is based on; without it the
        rendered notes are exactly the template with {{ENGINE_NEXT}} absent, and the machine line is unchanged."""
        root = self.folder()
        changelog = root / "changelog.json"
        release.save(changelog, [{"version": "v0.50.0", "build": "0.50.0", "min_automas": "5.9.0-beta.1",
                                  "changes": {"修复": ["修好一处"]}, "changes_en": {"Fixed": ["Fixed one thing"]}}])
        archive, manifest = self.engine_artifact(root)
        info = release.next_engine_info(archive, manifest, "0.50.0")
        number = release.build_number("0.50")
        plain = release.render_notes({**release.text_fields("0.50.0", number, "37.2.10", changelog),
                                      **release.SAMPLE_ASSETS})
        text = release.render_notes({**release.text_fields("0.50.0", number, "37.2.10", changelog, engine=info),
                                     **release.SAMPLE_ASSETS})
        for part in ["新引擎 0.50.0", "；新引擎（预览）基于 QEMU 11（AOSP emu-main-next 17124834）。",
                     "new engine 0.50.0", "; the new engine (preview) is based on QEMU 11 (AOSP emu-main-next 17124834)."]:
            self.assertIn(part, text)
        checks.check_announcement(text, "v0.50.0", number)
        self.assertEqual(plain.splitlines()[0], text.splitlines()[0])
        self.assertNotIn("新引擎", plain)
        self.assertNotIn("new engine", plain)
        # the template with the placeholder taken out, everything else filled in
        expected = (release.HERE / "release-notes.template.md").read_text(encoding="utf-8")
        expected = expected.replace("{{ENGINE_NEXT}}", "").replace("{{ENGINE_NEXT_EN}}", "")
        fields = release.text_fields("0.50.0", number, "37.2.10", changelog)
        for key, value in {**fields, **release.SAMPLE_ASSETS}.items():
            expected = expected.replace("{{" + key + "}}", value)
        self.assertEqual(plain, expected)

    def test_base_md_records_the_new_engine_version(self):
        """The new engine has its own version table in its section: version -> goldfish patch directory, QEMU and
        gfxstream commits. The classic engine's version table and columns stay as they are."""
        root = self.folder()
        old = {"repo": "external/qemu", "upstream": "platform/external/qemu", "base": "a" * 40, "head": "b" * 40,
               "dir": "qemu/0.50.0", "count": 2, "tree": "c" * 40}
        s = {**old, "head": "d" * 40, "dir": "qemu/0.51.0", "count": 3, "tree": "e" * 40,
             "trees": [], "authors": [], "path": "patches/qemu/0.51.0"}
        engine = {"version": "0.51.0", "base_commit": "f" * 40,
                  "series": [{"repo": "hardware/generic/goldfish", "dir": "next/goldfish/17124834",
                              "base": "f" * 40, "patches": 6, "tree": "0" * 40}],
                  "upstream": [{"name": "qemu", "path": "external/qemu", "commit": "1" * 40},
                               {"name": "gfxstream", "path": "hardware/google/gfxstream", "commit": "2" * 40}],
                  "artifact": {"name": "sdk.zip", "size": 1, "sha256": "3" * 64}}
        next_section = ("## 新一代引擎（`patches/next/`）\n\n"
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
        row = ("| 0.51.0 | 0.51.0 | " + "3" * 64 + " | next/goldfish/17124834 | "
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
        old = "| 0.51.0（`Pkg.BuildId=0.51.0`） | 0.51.0 | " + "3" * 64 + " | next/goldfish/1 | a | b |"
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
                 "| --- | --- | --- | --- |\n| 0.50.0（`Pkg.BuildId=0.50.0`） | next/goldfish/17124834 | "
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
                               "series": [{"repo": "hardware/generic/goldfish", "dir": "next/goldfish/17124834",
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

    def test_components_are_pinned_and_complete(self):
        path = self.folder()
        launcher = path / "com.modavd.applist_2.apk"
        launcher.write_bytes(b"launcher")
        ime = path / release.IME_APK
        ime.write_bytes(b"ime")
        installer = path / release.INSTALLER_APK
        installer.write_bytes(b"installer")
        pins = path / "components.SHA256SUMS.txt"
        line = lambda f, name: release.sha(f) + "  components/" + name + "\n"
        pins.write_text(line(launcher, launcher.name), encoding="utf-8")
        without = SimpleNamespace(apk=str(launcher), ime_apk="", installer_apk="")
        with_ime = SimpleNamespace(apk=str(launcher), ime_apk=str(ime), installer_apk="")
        with_installer = SimpleNamespace(apk=str(launcher), ime_apk=str(ime), installer_apk=str(installer))
        self.assertEqual(list(release.pinned_components(without, pins)), ["components/" + launcher.name])
        # shipping an APK nobody pinned is refused
        with self.assertRaises(ValueError):
            release.pinned_components(with_ime, pins)
        pins.write_text(line(launcher, launcher.name) + line(ime, release.IME_APK), encoding="utf-8")
        self.assertEqual(sorted(release.pinned_components(with_ime, pins)), sorted(["components/" + launcher.name, "components/" + release.IME_APK]))
        with self.assertRaises(ValueError):
            release.pinned_components(with_installer, pins)
        pins.write_text(line(launcher, launcher.name) + line(ime, release.IME_APK) + line(installer, release.INSTALLER_APK), encoding="utf-8")
        self.assertEqual(sorted(release.pinned_components(with_installer, pins)),
                         sorted(["components/" + launcher.name, "components/" + release.IME_APK, "components/" + release.INSTALLER_APK]))
        with self.assertRaises(ValueError):
            release.pinned_components(with_ime, pins)
        pins.write_text(line(launcher, launcher.name) + line(ime, release.IME_APK), encoding="utf-8")
        # once pinned it has to come every time (else the incremental update deletes it), with exactly that content
        with self.assertRaises(ValueError):
            release.pinned_components(without, pins)
        ime.write_bytes(b"another build")
        with self.assertRaises(ValueError):
            release.pinned_components(with_ime, pins)
        ime.write_bytes(b"ime")
        # the desktop APK cannot take the IME's name, not even in another case (NTFS ignores case)
        only_ime = path / "only-ime.SHA256SUMS.txt"
        only_ime.write_text(line(ime, release.IME_APK), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "collides"):
            release.pinned_components(SimpleNamespace(apk=str(ime), ime_apk=str(ime)), only_ime)
        upper = path / "MODAVD-IME.APK"
        upper.write_bytes(b"ime")
        with self.assertRaisesRegex(ValueError, "collides"):
            release.pinned_components(SimpleNamespace(apk=str(upper), ime_apk=str(ime)), only_ime)
        # pin lines are distinct components/<name>, case-insensitively
        bad = path / "bad.SHA256SUMS.txt"
        bad.write_text(line(ime, release.IME_APK) + line(upper, "MODAVD-IME.APK"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "distinct"):
            release.pinned_components(with_ime, bad)
        # the ModAVDExtras files are not pinned here (extras_release checks them against ModAVDExtras' own release
        # checksums); they land at exactly extras/modavd_extras.dll and mumu-shim/shell/sdk/external_renderer_ipc.dll
        dll = path / "modavd_extras.dll"
        dll.write_bytes(b"dll")
        shim = path / "external_renderer_ipc.dll"
        shim.write_bytes(b"shim")
        with_extras = SimpleNamespace(apk=str(launcher), ime_apk=str(ime), extras_dll=str(dll), mumu_shim=str(shim))
        self.assertEqual(release.MUMU_SHIM, "mumu-shim/shell/sdk/external_renderer_ipc.dll")
        pins.write_text(line(launcher, launcher.name) + line(ime, release.IME_APK), encoding="utf-8")
        got = release.pinned_components(with_extras, pins)
        self.assertEqual(sorted(got), sorted(["components/" + launcher.name, "components/" + release.IME_APK,
                                              release.EXTRAS_DLL, release.MUMU_SHIM]))
        self.assertEqual((got[release.EXTRAS_DLL], got[release.MUMU_SHIM]), (dll, shim))
        # any build of them passes here: which one is right is extras_release's question
        dll.write_bytes(b"local build")
        self.assertEqual(release.pinned_components(with_extras, pins)[release.EXTRAS_DLL], dll)
        # a real package (--require-extras, set by the command line) must carry both, together
        required = SimpleNamespace(**{**vars(with_extras), "require_extras": True})
        self.assertEqual(sorted(release.pinned_components(required, pins)), sorted(got))
        with self.assertRaisesRegex(ValueError, r"Every package carries extras/modavd_extras.dll and "
                                                r"mumu-shim/shell/sdk/external_renderer_ipc.dll.*pass -ExtrasDll and -MumuShim"):
            release.pinned_components(SimpleNamespace(**{**vars(with_ime), "require_extras": True}), pins)
        self.assertEqual(sorted(release.pinned_components(with_ime, pins)),
                         sorted(["components/" + launcher.name, "components/" + release.IME_APK]))
        for key in ["extras_dll", "mumu_shim"]:
            with self.assertRaisesRegex(ValueError, "-ExtrasDll and -MumuShim go together"):
                release.pinned_components(SimpleNamespace(**{**vars(required), key: None}), pins)
            with self.assertRaises(FileNotFoundError):
                release.pinned_components(SimpleNamespace(**{**vars(with_extras), key: str(path / "gone.dll")}), pins)
        # no path outside components/ can be pinned, the ModAVDExtras ones included
        for other in [release.EXTRAS_DLL, release.MUMU_SHIM, "extras/other.dll", "modavd_extras.dll",
                      "extras/x/modavd_extras.dll", "EXTRAS/MODAVD_EXTRAS.DLL", "external_renderer_ipc.dll",
                      "mumu-shim/external_renderer_ipc.dll", "MUMU-SHIM/SHELL/SDK/EXTERNAL_RENDERER_IPC.DLL"]:
            bad.write_text(line(launcher, launcher.name) + release.sha(dll) + "  " + other + "\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "distinct components/<file name>.*not pinned here"):
                release.pinned_components(with_extras, bad)

    def test_draft_takes_tagged_components_only(self):
        """-DraftRelease (--require-tags) refuses a package whose manager or extras library is not tagged yet."""
        tagged = {"manager": {"version": "0.8.0", "tagged": True}, "ime": None, "extras": {"version": "0.1.2", "tagged": True},
                  "modavd": {"commit": "0" * 40}}
        pending = {**tagged, "manager": {"version": "0.8.0", "tagged": False}, "extras": {"version": "0.1.3", "tagged": False}}
        draft = SimpleNamespace(require_tags=True)
        release.check_tagged(draft, tagged)
        # a snapshot written before the key existed was at its tags
        release.check_tagged(draft, {**tagged, "manager": {"version": "0.8.0"}})
        release.check_tagged(SimpleNamespace(require_tags=False), pending)
        release.check_tagged(SimpleNamespace(), pending)
        with self.assertRaisesRegex(ValueError, r"Not tagged yet: manager v0\.8\.0, extras v0\.1\.3"):
            release.check_tagged(draft, pending)
        with self.assertRaisesRegex(ValueError, r"Not tagged yet: extras v0\.1\.3;"):
            release.check_tagged(draft, {**pending, "manager": tagged["manager"]})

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
            release.extend_texts(dest, "go1.26.5")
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
        release.extend_texts(tree, "go1.26.5")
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
                     "https://github.com/wxxsfxyzm/InstallerX-Revived", "InstallerX-Revived-26.09-816ea54141c4.tar.xz"]:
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
                    release.extend_texts(tree, "go1.26.5")
        (tree / "LICENSES/NOTICE.txt").write_text(notice, encoding="utf-8")
        rows_icon = [list(r) for r in rows]
        rows_icon[1][0] = release.ICON_ENTRY
        (tree / "LICENSES/NOTICE.csv").write_text(release.render_csv(rows_icon), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "NOTICE.csv: entry 'ModAVD program icon \\(fan art\\)'"):
            release.extend_texts(tree, "go1.26.5")
        # a file to take out that the reviewed texts do not name (any more): refuse rather than guess, in either text
        (tree / "LICENSES/NOTICE.csv").write_text(release.render_csv(rows), encoding="utf-8")
        (tree / "LICENSES/NOTICE.txt").write_text(notice.replace("(package root) tools/collect-info.ps1\n", ""), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "NOTICE.txt.*collect-info.ps1"):
            release.extend_texts(tree, "go1.26.5")
        (tree / "LICENSES/NOTICE.txt").write_text(notice, encoding="utf-8")
        rows_gone = [list(r) for r in rows]
        rows_gone[2][3] = rows_gone[2][3].replace(" (package root) tools/collect-info.ps1", "")
        (tree / "LICENSES/NOTICE.csv").write_text(release.render_csv(rows_gone), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "NOTICE.csv.*collect-info.ps1"):
            release.extend_texts(tree, "go1.26.5")
        (tree / "LICENSES/NOTICE.txt").write_text(notice, encoding="utf-8")
        (tree / "LICENSES/NOTICE.csv").write_text(release.render_csv(rows), encoding="utf-8")
        # an entry the texts were reviewed with is gone: refuse rather than guess
        (tree / "LICENSES/NOTICE.txt").write_text(notice.replace("ModAVD scripts and documents", "Scripts"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "ModAVD scripts and documents"):
            release.extend_texts(tree, "go1.26.5")
        # from good texts again: a file nobody listed
        for rel, data in [("LICENSES/NOTICE.txt", notice), ("LICENSES/NOTICE.csv", release.render_csv(rows))]:
            (tree / rel).write_text(data, encoding="utf-8")
        release.extend_texts(tree, "go1.26.5")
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

    def test_texts_name_the_community_manager_only_when_shipped(self):
        """extend_texts appends config/notice-community-manager.* (with the release's tag) only for a package that carries
        the community manager; without it the texts are what they were."""
        root = self.folder()
        without, shipped = root / "without", root / "with"
        for tree in (without, shipped):
            tree.mkdir()
            self.notice_tree(tree)
        release.extend_texts(without, "go1.26.5")
        release.check_notice_coverage(without)
        text = (without / "LICENSES/NOTICE.txt").read_text(encoding="utf-8")
        table = (without / "LICENSES/NOTICE.csv").read_text(encoding="utf-8")
        self.assertNotIn("NuxtUI", text)
        self.assertNotIn("NuxtUI", table)
        # the program at the root without its entry: refused
        (without / release.COMMUNITY_EXE).write_bytes(b"x")
        with self.assertRaisesRegex(ValueError, r"no entry for: ModAVD-NuxtUI\(beta\)\.exe$"):
            release.check_notice_coverage(without)

        tag = "v0.45.0-nuxtui.1"
        (shipped / release.COMMUNITY_EXE).write_bytes(b"x")
        (shipped / release.COMMUNITY_NOTICE).write_bytes(b"notice")
        release.extend_texts(shipped, "go1.26.5", community={"tag": tag})
        release.check_notice_coverage(shipped)
        text2 = (shipped / "LICENSES/NOTICE.txt").read_text(encoding="utf-8")
        block = release.NOTICE_COMMUNITY.read_text(encoding="utf-8").replace("{{COMMUNITY_TAG}}", tag).rstrip("\n") + "\n\n"
        # the same texts plus its entry, after config/notice-additions.txt and before Part 3
        self.assertEqual(text2.replace(block, ""), text)
        self.assertEqual(text2.count(f"(package root) {release.COMMUNITY_EXE}\n"), 1)
        self.assertLess(text2.index("ModAVD arm64 execution bridge"), text2.index(block))
        self.assertLess(text2.index(block), text2.index("# PART 3."))
        for part in [f"ModAVD-NuxtUI community manager {tag} (ModAVD-NuxtUI(beta).exe)", "not by the ModAVD project",
                     "LICENSES\\ModAVD-NuxtUI-NOTICE.txt", "GNU Affero General Public License", f"at tag {tag}"]:
            self.assertIn(part, block)
        self.assertNotIn("{{", text2)
        rows = list(release.csv.reader(io.StringIO(table)))
        rows2 = list(release.csv.reader(io.StringIO((shipped / "LICENSES/NOTICE.csv").read_text(encoding="utf-8"))))
        self.assertEqual(rows2[:-1], rows)
        self.assertEqual(rows2[-1][:4], [f"ModAVD-NuxtUI community manager {tag} (ModAVD-NuxtUI(beta).exe)",
                                         "https://www.gnu.org/licenses/agpl-3.0.html", "AGPL-3.0-or-later",
                                         f"(package root) {release.COMMUNITY_EXE}"])
        self.assertEqual(len(rows2[-1]), len(rows2[0]))
        self.assertNotIn("{{", rows2[-1][5])

    def community_zip(self, root, version="0.45.0-nuxtui.1", files=None):
        """A community manager release asset ModAVD-NuxtUI-<version>-win-x64.zip in `root` (as its release builds it:
        the program, its own copy of the command line, LICENSE, NOTICE) and that release's SHA256SUMS.txt next to it."""
        root.mkdir(parents=True, exist_ok=True)
        if files is None:
            files = {release.COMMUNITY_EXE: b"nuxt", "tools/modavd.exe": b"cli-community", "modavd-manager.json": b"{}",
                     "LICENSE": (release.REPO / "package/LICENSE").read_bytes(), "NOTICE": "Copyright 社区\n".encode(),
                     "LICENSES/Go-LICENSE.txt": b"bsd"}
        path = root / f"ModAVD-NuxtUI-{version}-win-x64.zip"
        with zipfile.ZipFile(path, "w") as z:
            for name, data in files.items():
                z.writestr(name, data)
        (root / "SHA256SUMS.txt").write_text(self.sums_line(release.COMMUNITY_EXE, files.get(release.COMMUNITY_EXE, b"")) +
                                             self.sums_line("modavd.exe", files.get("tools/modavd.exe", b"")) +
                                             self.sums_line(path.name, path.read_bytes()), encoding="utf-8")
        return path

    def flutter_zip(self, root, extra=None):
        """Tiny stand-ins. Nothing in it is reviewed any more: any font, manifest or runtime file is taken as it is."""
        root.mkdir(parents=True, exist_ok=True)
        path = root / "ModAVD-FlutterUI-0.52.0-flutterui.1-win-x64.zip"
        a = release.FLUTTER_ROOT + "data/flutter_assets/"
        files = {"ModAVD.exe": b"flutter", "NOTICE": b"notice\r\n", "LICENSE": (release.REPO / "package/LICENSE").read_bytes(),
                 "tools/modavd.exe": b"not official", "modavd-manager.json": b"{}", "ui/other.exe": b"no",
                 "ui/flutter/flutter_windows.dll": b"engine", "ui/flutter/modavd_fluent.exe": b"runner",
                 "ui/flutter/data/app.so": b"app", "ui/flutter/data/icudtl.dat": b"icu",
                 "ui/flutter/file_selector_windows_plugin.dll": b"plugin", a + "AssetManifest.bin": b"assets",
                 a + "NOTICES.Z": b"not even gzip",
                 a + "FontManifest.json": b'[{"fonts":[{"asset":"assets/fonts/GoogleSans.ttf"}]}]',
                 a + "assets/fonts/GoogleSans.ttf": b"font", a + "assets/fonts/googlesans-OFL.txt": b"ofl",
                 **(extra or {})}
        with zipfile.ZipFile(path, "w") as z:
            for name, data in files.items():
                if data is not None:
                    z.writestr(name, data)
        return path

    def test_flutter_latest_and_optional_sums(self):
        root = self.folder()
        path = self.flutter_zip(root / "release")
        tag = "independent-beta.2"  # the actual tag, not the package version or the ZIP version
        assets = [{"name": path.name, "digest": "sha256:" + release.sha(path)}]
        sums = None

        def gh(*argv):
            self.assertEqual(argv[:2], ("gh", "release"))
            self.assertIn(release.FLUTTER_REPO, argv)
            if argv[2] == "list":
                self.assertIn("--exclude-drafts", argv)
                self.assertNotIn("--exclude-pre-releases", argv)
                return json.dumps([{"tagName": tag}])
            self.assertEqual(argv[3], tag)
            if argv[2] == "view":
                return json.dumps({"tagName": tag, "isDraft": False, "assets": assets})
            self.assertEqual(argv[2], "download")
            dest = Path(argv[argv.index("--dir") + 1])
            shutil.copy(path, dest / path.name)
            if sums is not None:
                self.assertIn("SHA256SUMS.txt", argv)
                (dest / "SHA256SUMS.txt").write_text(sums, encoding="utf-8")

        with mock.patch.object(release, "run", return_value="[]"), self.assertRaisesRegex(ValueError, "no usable"):
            release.select_flutter("latest", root)
        with mock.patch.object(release, "run", side_effect=[json.dumps([{"tagName": tag}]),
                                                           json.dumps({"isDraft": True, "tagName": tag, "assets": assets})]):
            with self.assertRaisesRegex(ValueError, "non-draft"):
                release.select_flutter("latest", root)
        with mock.patch.object(release, "run", side_effect=gh):
            selected = release.select_flutter("latest", root)
            info = release.flutter_release(selected["path"], tag)
            self.assertEqual(selected["pin"], release.flutter_pin(info))
            self.assertIsNone(info["sums_sha256"])
            self.assertEqual(info["zip_sha256"], release.sha(path))
            self.assertEqual(info["files"][release.FLUTTER_EXE], hashlib.sha256(b"flutter").hexdigest())
            self.assertEqual(info["files"]["ui/flutter/data/app.so"], hashlib.sha256(b"app").hexdigest())
            table = "\n".join(release.flutter_table(info))
            for value in [tag, "locally calculated", release.sha(path), *info["files"], *info["files"].values()]:
                self.assertIn(value, table)
            self.assertEqual(release.select_flutter("latest", root), selected)
            assets.append({"name": "SHA256SUMS.txt"})
            with self.assertRaisesRegex(ValueError, "missing published"):
                release.select_flutter("latest", root)
            listed = self.sums_line(path.name, path.read_bytes())
            for sums in (self.sums_line(path.name, b"wrong"), listed + self.sums_line("ModAVD.exe", b"wrong"),
                         listed + self.sums_line("ui/flutter/data/app.so", b"wrong")):
                with self.assertRaisesRegex(ValueError, "differs from SHA256SUMS"):
                    release.select_flutter("latest", root)
            sums = listed + self.sums_line("ui/flutter/missing.dll", b"missing")
            with self.assertRaisesRegex(ValueError, "missing.dll"):
                release.select_flutter("latest", root)
            sums = listed + self.sums_line("ModAVD.exe", b"flutter")
            self.assertNotEqual(release.select_flutter("latest", root)["pin"], selected["pin"])
            assets[1]["digest"] = "sha256:" + "0" * 64
            with self.assertRaisesRegex(ValueError, "SHA256SUMS.txt differs from the GitHub asset digest"):
                release.select_flutter("latest", root)
            assets[0]["digest"] = "sha256:" + "0" * 64
            with self.assertRaisesRegex(ValueError, "asset digest"):
                release.select_flutter("latest", root)

    def test_flutter_any_font_and_owner_name_are_taken(self):
        """Whether it works is not checked: unknown fonts, a FontManifest naming them, a NOTICES.Z that is not
        gzip and a build that only runs under its original ModAVD.exe name are all packaged as they are."""
        root = self.folder()
        a = release.FLUTTER_ROOT + "data/flutter_assets/"
        extra = {a + "packages/fluent_ui/fonts/SegoeIcons.ttf": b"unreviewed",
                 a + "packages/fluent_ui/fonts/FluentIcons.ttf": b"unreviewed",
                 a + "FontManifest.json": b'[{"fonts":[{"asset":"missing.ttf"}]}]',
                 a + "NOTICES.Z": b"not gzip"}
        info = release.flutter_release(self.flutter_zip(root / "any", extra))
        self.assertEqual(info["tag"], "v0.52.0-flutterui.1")
        for name in extra:
            self.assertIn(name, info["files"])
        self.assertEqual(info["files"][release.FLUTTER_EXE], hashlib.sha256(b"flutter").hexdigest())

    def test_flutter_rejects_unsafe_zip(self):
        root = self.folder()
        for i, (name, value, error) in enumerate([
                ("ModAVD.exe", None, "lacks"), ("NOTICE", None, "lacks"),
                ("ui/flutter/../../ModAVD.exe", b"x", "Unsafe"),
                ("ui/flutter/con.txt", b"x", "unsafe"), ("ui/flutter/Data/APP.SO", b"x", "duplicate"),
                ("ui/flutter/data", b"x", "collision"), ("ui/flutter/data:a", b"x", "unsafe")]):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, error):
                release.flutter_release(self.flutter_zip(root / str(i), {name: value}))
        path = root / "ModAVD-FlutterUI-0.1-win-x64.zip"
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("ModAVD.exe", b"x")
            z.writestr("NOTICE", b"n")
        with self.assertRaisesRegex(ValueError, "lacks ui/flutter/"):
            release.flutter_release(path)

    def assemble_flutter_fixture(self, root, selected, nuxt=None):
        args = self.public_repos(root)
        args.community_manager = nuxt
        if selected:
            args.community_flutter, args.flutter_pin = selected["path"], selected["pin"]
        args.version = args.build = "0.53.0"
        args.output, args.snapshot, args.sdk = root / "out", root / "input.json", root / "sdk"
        args.package, args.changelog = root, None
        release.save(args.snapshot, {"build": args.build})
        tree = args.output / "release" / release.package_name(args.version)
        tree.mkdir(parents=True)
        self.notice_tree(root)
        # no Apache-2.0.txt: FlutterUI no longer requires one for Material Icons
        (root / "LICENSES/Apache-2.0.txt").unlink()
        self.notice_tree(tree)
        with (mock.patch.object(release, "read_changelog", return_value=[{"min_automas": "5.9.0-beta.1"}]),
              mock.patch.object(release, "sdk_upstream", return_value="37.2.10"),
              mock.patch.object(release, "copy_sdk", return_value=([], {})), mock.patch.object(release, "copy_pinned_components")):
            release.assemble(args)
        self.write_zip(args.output / (tree.name + ".zip"), tree, "")
        release.verify_zip(args)
        return args, tree, release.load(args.output / "snapshot.json")["own"]

    def test_flutter_assembly_with_nuxt_and_snapshot(self):
        root = self.folder()
        path = self.flutter_zip(root / "flutter")
        selected = release.select_flutter(path, root)
        args, tree, own = self.assemble_flutter_fixture(root, selected, self.community_zip(root / "nuxt"))
        info = own["community_flutter"]
        self.assertEqual(info["tag"], "v0.52.0-flutterui.1")
        self.assertEqual(info["zip_sha256"], release.sha(path))
        self.assertNotIn(str(root), json.dumps(info))
        for name, digest in info["files"].items():
            self.assertEqual(release.sha(tree / name), digest)
        for name, blob in [("ModAVD.exe", b"gui"), ("tools/modavd.exe", b"cli"), (release.COMMUNITY_EXE, b"nuxt"),
                           (release.FLUTTER_EXE, b"flutter"), (release.FLUTTER_NOTICE, b"notice\r\n")]:
            self.assertEqual((tree / name).read_bytes(), blob)
        for name in ["ui/other.exe", "modavd-manager.json", "LICENSE"]:
            self.assertFalse((tree / name).exists())
        for ext in ("txt", "csv"):
            notice = (tree / f"LICENSES/NOTICE.{ext}").read_text(encoding="utf-8")
            for part in (info["tag"], own["community"]["tag"], "GoogleSans.ttf", "googlesans-OFL.txt", "NOTICES.Z",
                         "BSD-3-Clause"):
                self.assertIn(part, notice)
            self.assertNotIn("{{", notice)
        (tree / "sdk/emulator/NOTICE.csv").write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "missing FlutterUI notices"):
            release.verify_zip(args)
        (tree / "ui/flutter/data/app.so").write_bytes(b"tampered")
        with self.assertRaisesRegex(ValueError, "differ from snapshot"):
            release.verify_zip(args)
        path.with_name("SHA256SUMS.txt").write_text(self.sums_line(path.name, path.read_bytes()), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "changed after selection"):
            release.public_sources(args)

    @unittest.skipUnless(shutil.which("pwsh"), "needs pwsh")
    def test_flutter_unavailable_and_bad_sums_warn_and_still_package(self):
        root = self.folder()
        bad = self.flutter_zip(root / "release")
        bad.with_name("SHA256SUMS.txt").write_text(self.sums_line(bad.name, b"wrong"), encoding="utf-8")
        script = ("$ErrorActionPreference='Stop'; $selected = & $env:SELECT_SCRIPT -Source $env:SOURCE_PATH "
                  "-Python $env:INTERPRETER -Root $env:OUTPUT_DIR; if ($selected) {throw 'unexpected UI'}; 'continued'")
        for source in [root / bad.name, bad]:
            result = subprocess.run(["pwsh", "-NoProfile", "-Command", script], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    env=dict(os.environ, SELECT_SCRIPT=str(HERE / "select-flutter.ps1"), SOURCE_PATH=str(source),
                                             INTERPRETER=sys.executable, OUTPUT_DIR=str(root)))
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertIn(b"FlutterUI", result.stdout)
            self.assertIn(b"continued", result.stdout)
        _, tree, own = self.assemble_flutter_fixture(root, None)
        self.assertIsNone(own["community_flutter"])
        self.assertFalse((tree / "ui").exists())
        for ext in ("txt", "csv"):
            self.assertNotIn(b"FlutterUI", (tree / f"LICENSES/NOTICE.{ext}").read_bytes())

    def test_community_release_checked_against_its_checksums(self):
        root = self.folder()
        good = self.community_zip(root / "good")
        info = release.community_release(str(good))
        self.assertEqual({k: info[k] for k in ("repo", "version", "tag", "zip", "file", "sha256")},
                         {"repo": "ModAVD/ModAVD-NuxtUI", "version": "0.45.0-nuxtui.1", "tag": "v0.45.0-nuxtui.1",
                          "zip": good.name, "file": release.COMMUNITY_EXE, "sha256": hashlib.sha256(b"nuxt").hexdigest()})
        self.assertEqual(info["zip_sha256"], release.sha(good))
        self.assertEqual(info["notice_sha256"], hashlib.sha256("Copyright 社区\n".encode()).hexdigest())
        # a plain release version too
        self.assertEqual(release.community_release(str(self.community_zip(root / "plain", "0.46.0")))["tag"], "v0.46.0")
        # no ZIP given, or not one named like its release asset
        for name in [None, "", str(root / "x.zip")]:
            with self.assertRaisesRegex(ValueError, "must be ModAVD-NuxtUI-<version>-win-x64.zip"):
                release.community_release(name)
        for name in ["ModAVD-NuxtUI-latest-win-x64.zip", "ModAVD-NuxtUI-0.45-win-x64.zip", "ModAVDManager-0.45.0-win-x64.zip",
                     "ModAVD-NuxtUI-0.45.0-win-arm64.zip", "ModAVD-NuxtUI-0.45.0-nuxtui.1-win-x64.zip.part"]:
            other = root / "names" / name
            other.parent.mkdir(exist_ok=True)
            other.write_bytes(good.read_bytes())
            (other.parent / "SHA256SUMS.txt").write_bytes((good.parent / "SHA256SUMS.txt").read_bytes())
            with self.assertRaisesRegex(ValueError, "must be ModAVD-NuxtUI-<version>-win-x64.zip"):
                release.community_release(str(other))
        # the ZIP missing, or its SHA256SUMS.txt not next to it
        with self.assertRaises(FileNotFoundError):
            release.community_release(str(root / "gone" / good.name))
        nosums = self.community_zip(root / "nosums")
        (nosums.parent / "SHA256SUMS.txt").unlink()
        with self.assertRaisesRegex(FileNotFoundError, "SHA256SUMS.txt"):
            release.community_release(str(nosums))
        # SHA256SUMS.txt lists another program, another ZIP, or not the ZIP at all
        sums = good.parent / "SHA256SUMS.txt"
        listed = sums.read_text(encoding="utf-8")
        for broken, what in [(listed.replace(hashlib.sha256(b"nuxt").hexdigest(), "0" * 64), r"ModAVD-NuxtUI\(beta\)\.exe"),
                             (listed.replace(release.sha(good), "1" * 64), re.escape(good.name)),
                             ("".join(l + "\n" for l in listed.splitlines() if not l.endswith(good.name)), re.escape(good.name))]:
            sums.write_text(broken, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, what + " in .* does not match its SHA256SUMS.txt"):
                release.community_release(str(good))
        sums.write_text(listed, encoding="utf-8")
        release.community_release(str(good))
        # a ZIP without the program or its NOTICE; a LICENSE that is not the AGPL-3.0 full text (CRLF is fine)
        agpl = (release.REPO / "package/LICENSE").read_bytes().replace(b"\r\n", b"\n")
        base = {release.COMMUNITY_EXE: b"nuxt", "LICENSE": agpl, "NOTICE": b"n"}
        for drop in [release.COMMUNITY_EXE, "NOTICE", "LICENSE"]:
            path = self.community_zip(root / ("no-" + drop.replace("(", "").replace(")", "")), files={k: v for k, v in base.items() if k != drop})
            with self.assertRaisesRegex(ValueError, f"has no {re.escape(drop)}"):
                release.community_release(str(path))
        path = self.community_zip(root / "mit", files={**base, "LICENSE": b"MIT License\n"})
        with self.assertRaisesRegex(ValueError, "LICENSE is not the AGPL-3.0 full text"):
            release.community_release(str(path))
        release.community_release(str(self.community_zip(root / "crlf", files={**base, "LICENSE": agpl.replace(b"\n", b"\r\n")})))

    def test_community_manager_only_program_and_notice_copied(self):
        """With --community-manager the package gets its program at the root and its NOTICE under LICENSES/, nothing else
        of its ZIP: tools/modavd.exe stays ModAVD's own, modavd-manager.json and its LICENSE stay out."""
        root = self.folder()
        args = self.public_repos(root)
        self.assertIsNone(release.public_sources(args)["community"])
        zip_path = self.community_zip(root / "community")
        args.community_manager = str(zip_path)
        own = release.public_sources(args)
        self.assertEqual((own["community"]["tag"], own["community"]["sha256"]), ("v0.45.0-nuxtui.1", hashlib.sha256(b"nuxt").hexdigest()))
        self.assertIn(f"community manager ModAVD/ModAVD-NuxtUI v0.45.0-nuxtui.1 ({release.COMMUNITY_EXE} {own['community']['sha256']})",
                      release.describe_sources(own))
        self.assertNotIn("community", release.describe_sources({**own, "community": None}))
        dest = root / "tree"
        release.copy_public_files(own, args.manager, dest, args.community_manager)
        self.assertEqual(sorted(p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file()),
                         ["LICENSES/ModAVD-NuxtUI-NOTICE.txt", release.COMMUNITY_EXE, "ModAVD.exe",
                          "tools/modavd-bridge.ps1", "tools/modavd.exe"])
        self.assertEqual((dest / release.COMMUNITY_EXE).read_bytes(), b"nuxt")
        self.assertEqual((dest / release.COMMUNITY_NOTICE).read_bytes(), "Copyright 社区\n".encode())
        self.assertEqual((dest / "tools/modavd.exe").read_bytes(), b"cli")
        # not checked by public_sources, or the ZIP replaced after it was checked: refused
        with self.assertRaisesRegex(ValueError, "was not checked"):
            release.copy_public_files({**own, "community": None}, args.manager, root / "tree2", args.community_manager)
        with zipfile.ZipFile(zip_path, "w") as z:
            z.writestr(release.COMMUNITY_EXE, b"other")
            z.writestr("NOTICE", "Copyright 社区\n".encode())
        with self.assertRaisesRegex(ValueError, r"ModAVD-NuxtUI\(beta\)\.exe in .* changed since it was checked"):
            release.copy_public_files(own, args.manager, root / "tree3", args.community_manager)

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

    def test_payload_checked_by_content(self):
        """assemble checks the bridge and prefetch files in the SDK tree against tools/gate/payload.SHA256SUMS.txt:
        an older file under the same name in a reused SDK tree is refused."""
        emulator = self.folder()
        sums = emulator / "sums.txt"
        good = b"prefetch-new"
        sums.write_text(f"{hashlib.sha256(good).hexdigest()}  resources/modavd/modavd-prefetch\n", encoding="utf-8")
        with self.assertRaisesRegex(FileNotFoundError, "modavd-prefetch is missing"):
            release.check_payload(emulator, sums)
        (emulator / "resources/modavd").mkdir(parents=True)
        (emulator / "resources/modavd/modavd-prefetch").write_bytes(b"prefetch-old")
        with self.assertRaisesRegex(ValueError, "not the pinned payload"):
            release.check_payload(emulator, sums)
        (emulator / "resources/modavd/modavd-prefetch").write_bytes(good)
        release.check_payload(emulator, sums)
        # the real pin file parses and names every payload file under resources/modavd
        names = [l.split()[1] for l in release.PAYLOAD_SUMS.read_text(encoding="utf-8").splitlines() if l.strip()]
        self.assertIn("resources/modavd/modavd-prefetch", names)

    def test_installer_apk_requires_source_repo_and_manager_support(self):
        """Shipping components/installerx-revived.apk requires the pinned upstream source checkout (for GPL-3.0 source
        bundling) and a ModAVDManager commit that contains internal/emu/installerx.go."""
        root = self.folder()
        args = self.public_repos(root)
        ix_apk = root / "InstallerX-Revived-online-26.09.apk"
        ix_apk.write_bytes(b"ix-apk")
        ix_repo = root / "installerx"
        self.commit_files(ix_repo, {"LICENSE": b"GPL-3.0\n", "app/build.gradle.kts": b"plugins {}\n"}, "26.09")
        ix_commit = release.git(ix_repo, "rev-parse", "26.09^{commit}")
        with_ix = SimpleNamespace(**{**vars(args), "installer_apk": str(ix_apk), "installer_repo": str(ix_repo)})
        # missing --installer-repo
        with self.assertRaisesRegex(ValueError, "InstallerX-Revived checkout"):
            release.public_sources(SimpleNamespace(**{**vars(args), "installer_apk": str(ix_apk)}))
        # tag points at an unpinned commit
        with self.assertRaisesRegex(ValueError, "tag 26\\.09 is at .* expected"):
            release.public_sources(with_ix)
        # pinned commit matches, but ModAVDManager v0.2.0 lacks internal/emu/installerx.go
        with mock.patch.dict(release.INSTALLER_UPSTREAM, {"commit": ix_commit}):
            with self.assertRaisesRegex(ValueError, r"has no internal/emu/installerx\.go"):
                release.public_sources(with_ix)
            # upgrade ModAVDManager to a tag that includes internal/emu/installerx.go
            mgr_zip = root / "ModAVDManager-0.3.0-win-x64.zip"
            programs = {"ModAVD.exe": b"gui3", "tools/modavd.exe": b"cli3"}
            with zipfile.ZipFile(mgr_zip, "w") as z:
                for name, data in programs.items():
                    z.writestr(name, data)
            listed = {**programs, mgr_zip.name: mgr_zip.read_bytes()}
            self.commit_files(root / "mgr", {
                "internal/emu/installerx.go": b"package emu\n",
                "release/0.3.0.SHA256SUMS.txt": "".join(self.sums_line(n, d) for n, d in sorted(listed.items())).encode(),
            }, "v0.3.0")
            ready = SimpleNamespace(**{**vars(with_ix), "manager": str(mgr_zip)})
            own = release.public_sources(ready)
            self.assertEqual(own["installer"]["commit"], ix_commit)
            self.assertEqual(own["installer"]["archive"], f"InstallerX-Revived-26.09-{ix_commit[:12]}.tar.xz")
            self.assertIn(f"InstallerX-Revived 26.09 ({ix_commit[:12]})", release.describe_sources(own))
            # archiving is reproducible and preserves the pinned tree
            results = []
            for n in "ab":
                (root / n / "source").mkdir(parents=True)
                results.append(release.installer_sources(root / n, root / n / "source", own["installer"]))
            self.assertEqual(results[0], results[1])
            with tarfile.open(root / "a/source" / own["installer"]["archive"]) as tar:
                self.assertIn("InstallerX-Revived-26.09/LICENSE", tar.getnames())
                self.assertIn("InstallerX-Revived-26.09/app/build.gradle.kts", tar.getnames())
            src_text = release.installer_sources_text(own["installer"])
            for part in ["7. 第三方应用组件", own["installer"]["archive"], ix_commit[:12],
                         "InstallerX-Revived-online-26.09.apk", "GPL-3.0-only", "LICENSES\\GPL-3.0.txt"]:
                self.assertIn(part, src_text)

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

    def public_repos(self, root, profile=None, bridge=None):
        """Stand-ins for the public checkouts: ModAVDManager with tag v0.2.0 and its release checksums, ModAVDHostIME
        with tag v1.0.0, and a ModAVD checkout with package/ and bridge/. Returns the arguments public_sources reads."""
        manager = root / "ModAVDManager-0.2.0-win-x64.zip"
        programs = {"ModAVD.exe": b"gui", "tools/modavd.exe": b"cli"}
        with zipfile.ZipFile(manager, "w") as z:
            for name, data in programs.items():
                z.writestr(name, data)
        listed = {**programs, manager.name: manager.read_bytes()}
        bridge_files = {}
        if bridge:
            names, entries = [], []
            for var, (name, blob) in zip(("nextShimName", "nextGateName"), bridge.items()):
                names.append(f'{var} = "{name}"')
                entries.append(f'{{Name: {var}, Size: {len(blob)}, SHA256: "{hashlib.sha256(blob).hexdigest()}"}},')
            go = "\n".join([*names, "func nextBridgeProfile() kernelsu.Profile {",
                            "return kernelsu.Profile{Files: []kernelsu.File{", *entries, "}}", "}"])
            bridge_files = {release.NEXT_BRIDGE_PROFILE: go.encode(), "internal/emu/bridge_next_control.go": b"x"}
        self.commit_files(root / "mgr", {**bridge_files, **({release.KERNELSU_PROFILE_FILE: profile} if profile else {}),
                                         "go.mod": b"module modavd\n\ngo 1.26\n\ntoolchain go1.26.5\n", "main.go": b"package main\n",
                                         "main_test.go": b"package main\n",
                                         "internal/root/root.go": b'package root\nconst (\n'
                                             b' LauncherPackage = "com.modavd.applist" // HOME\n'
                                             b' LauncherAPKName = "com.modavd.applist_2.apk"\n'
                                             b' LauncherVersion = "1.1.0"\n LauncherVersionCode = 2\n LauncherAPKSize = 8\n)\n',
                                         "release/0.2.0.SHA256SUMS.txt": "".join(self.sums_line(n, d) for n, d in sorted(listed.items())).encode()},
                          "v0.2.0")
        apk = root / "modavd-ime.apk"
        apk.write_bytes(b"apk")
        self.commit_files(root / "ime", {"ime/AndroidManifest.xml": b"<manifest/>\n",
                                         "release/1.0.0.SHA256SUMS.txt": self.sums_line(release.IME_APK, b"apk").encode()}, "v1.0.0")
        # ModAVDExtras at tag v<EXTRAS_V>, whose release checksums list the DLL (in the order its workflow writes)
        dll = root / "modavd_extras.dll"
        dll.write_bytes(b"dll")
        shim = root / "external_renderer_ipc.dll"
        shim.write_bytes(b"shim")
        version = EXTRAS_V
        self.commit_files(root / "extras", {"CMakeLists.txt": f"project(ModAVDExtras VERSION {version} LANGUAGES C)\n".encode(),
                                            "LICENSE": b"lgpl\n", "COPYING": b"gpl\n", "src/core.c": b"int x;\n",
                                            f"release/{version}.SHA256SUMS.txt": (self.sums_line("external_renderer_ipc.dll", b"shim") +
                                                                                  self.sums_line("modavd_extras.dll", b"dll")).encode()},
                          "v" + version)
        sums = "".join(self.sums_line(k, b) for k, b in (bridge or {}).items())
        self.commit_files(root / "pub", {**({release.NEXT_BRIDGE_SUMS: sums.encode()} if bridge else {}),
                                         ".gitattributes": b"package/** -text\nbridge/** -text\nprefetch/** -text\n",
                                         "README.md": b"# ModAVD\n",
                                         "patches/BASE.md": b"x\n", "bridge/nbshim/modavd_bridge.rc": b"service modavd\r\n",
                                         "bridge/nbshim/jni/native_bridge_shim.cc": b"int x;\n",
                                         "prefetch/src/prefetch.c": b"int y;\n",
                                         # a batch file left in package/ is not shipped
                                         "package/补全组件.bat": b"bat\r\n",
                                         **{f"package/{n}": f"{n}\r\n".encode() for n in release.PACKAGE_TOOLS}})
        return SimpleNamespace(manager=str(manager), manager_repo=str(root / "mgr"), ime_apk=str(apk), ime_repo=str(root / "ime"),
                               extras_dll=str(dll), mumu_shim=str(shim), extras_repo=str(root / "extras"),
                               repository=str(root / "pub"))

    def test_public_sources_checked_against_release_checksums(self):
        root = self.folder()
        args = self.public_repos(root)
        own = release.public_sources(args)
        self.assertEqual((own["manager"]["version"], own["manager"]["tag"], own["manager"]["go"]), ("0.2.0", "v0.2.0", "go1.26.5"))
        self.assertEqual(own["ime"]["tag"], "v1.0.0")
        self.assertEqual(own["modavd"]["commit"], release.git(root / "pub", "rev-parse", "HEAD"))
        self.assertIsNone(release.public_sources(SimpleNamespace(**{**vars(args), "ime_apk": None}))["ime"])
        dest = root / "tree"
        release.copy_public_files(own, args.manager, dest)
        self.assertEqual((dest / "tools/modavd.exe").read_bytes(), b"cli")
        self.assertEqual((dest / "tools/modavd-bridge.ps1").read_bytes(), b"modavd-bridge.ps1\r\n")
        self.assertEqual(sorted(p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file()),
                         ["ModAVD.exe", "tools/modavd-bridge.ps1", "tools/modavd.exe"])
        # a rebuilt ZIP under the published name
        other = root / "other" / Path(args.manager).name
        other.parent.mkdir()
        with zipfile.ZipFile(other, "w") as z:
            z.writestr("ModAVD.exe", b"gui")
            z.writestr("tools/modavd.exe", b"cli2")
        # a release whose checksums list this ZIP but another tools/modavd.exe
        v3 = root / "v3" / "ModAVDManager-0.3.0-win-x64.zip"
        v3.parent.mkdir()
        v3.write_bytes(other.read_bytes())
        self.commit_files(root / "mgr", {"release/0.3.0.SHA256SUMS.txt": (self.sums_line(v3.name, v3.read_bytes()) +
                                                                          self.sums_line("ModAVD.exe", b"gui") +
                                                                          self.sums_line("tools/modavd.exe", b"cli")).encode()}, "v0.3.0")
        unlisted = root / "unlisted.apk"
        unlisted.write_bytes(b"apk2")
        for change, message in [({"manager": str(other)}, "not the published one"),
                                ({"manager": str(v3)}, "tools/modavd.exe.*not the published one"),
                                ({"manager": str(root / "ModAVDManager.zip")}, "ModAVDManager-<version>-win-x64.zip"),
                                ({"manager_repo": str(root / "ime")}, "no tag v0.2.0"),
                                ({"ime_apk": str(unlisted)}, "No tag"),
                                ({"repository": str(root / "mgr")}, "ModAVD checkout")]:
            with self.assertRaisesRegex(ValueError, message):
                release.public_sources(SimpleNamespace(**{**vars(args), **change}))
        (root / "pub/package/modavd-bridge.ps1").write_bytes(b"changed\r\n")
        with self.assertRaisesRegex(ValueError, "uncommitted changes under package/"):
            release.public_sources(args)

    def test_untagged_ime_comes_from_the_release_branch(self):
        """The IME signed locally from the head of its release branch, before the serial release tags it: that head's
        versionName and checksum list decide, as for the manager; without the branch only a tag lists an APK."""
        root = self.folder()
        args = self.public_repos(root)
        ime, branch = root / "ime", "release/0.40"
        apk = root / "next" / "modavd-ime.apk"
        apk.parent.mkdir()
        apk.write_bytes(b"apk4")
        self.commit_files(ime, {"ime/AndroidManifest.xml": b'<manifest\n    android:versionCode="4001"\n    android:versionName="0.40.1">\n',
                                "release/0.40.1.SHA256SUMS.txt": self.sums_line(release.IME_APK, b"apk4").encode()})
        head = release.git(ime, "rev-parse", "HEAD")
        next_args = SimpleNamespace(**{**vars(args), "ime_apk": str(apk), "release_branch": branch})
        with self.assertRaisesRegex(ValueError, "No tag"):
            release.public_sources(next_args)
        release.git(ime, "update-ref", "refs/remotes/upstream/" + branch, head)
        got = release.public_sources(next_args)["ime"]
        self.assertEqual({k: got[k] for k in ("version", "tag", "commit", "tagged")},
                         {"version": "0.40.1", "tag": "v0.40.1", "commit": head, "tagged": False})
        self.assertIn(f"ModAVDHostIME v0.40.1 (NOT TAGGED YET: release branch head {head[:12]})",
                      release.describe_sources(release.public_sources(next_args)))
        with self.assertRaisesRegex(ValueError, r"Not tagged yet: ime v0\.40\.1"):
            release.checked_sources(SimpleNamespace(**{**vars(next_args), "require_tags": True}))
        # another APK is not the one the branch lists
        other = root / "other" / "modavd-ime.apk"
        other.parent.mkdir()
        other.write_bytes(b"local")
        with self.assertRaisesRegex(ValueError, "No tag"):
            release.public_sources(SimpleNamespace(**{**vars(next_args), "ime_apk": str(other)}))
        # the tagged release still wins for its APK
        self.assertEqual(release.public_sources(SimpleNamespace(**{**vars(args), "release_branch": branch}))["ime"]["tag"], "v1.0.0")
        # once tagged, the tag counts
        release.git(ime, "tag", "v0.40.1", head)
        got = release.public_sources(next_args)["ime"]
        self.assertEqual((got["commit"], got["tagged"]), (head, True))

    def test_untagged_components_come_from_the_release_branch(self):
        """Before a manager or extras version is tagged, it is taken at the head of upstream's release branch, checked
        against the checksums committed there; a tag, once it exists, wins."""
        root = self.folder()
        args = self.public_repos(root)
        mgr, extras, branch = root / "mgr", root / "extras", "release/0.40"
        with_branch = SimpleNamespace(**{**vars(args), "release_branch": branch})
        # everything tagged: the branch does not matter (it does not even exist)
        own = release.public_sources(with_branch)
        self.assertEqual((own["manager"]["tagged"], own["extras"]["tagged"]), (True, True))
        self.assertEqual(own, release.public_sources(args))
        # manager 0.4.0 prepared on the release branch, not tagged
        zip4 = root / "next" / "ModAVDManager-0.4.0-win-x64.zip"
        zip4.parent.mkdir()
        with zipfile.ZipFile(zip4, "w") as z:
            z.writestr("ModAVD.exe", b"gui4")
            z.writestr("tools/modavd.exe", b"cli4")
        sums = (self.sums_line(zip4.name, zip4.read_bytes()) + self.sums_line("ModAVD.exe", b"gui4") +
                self.sums_line("tools/modavd.exe", b"cli4")).encode()
        self.commit_files(mgr, {"release/0.4.0.SHA256SUMS.txt": sums, "internal/buildinfo/buildinfo.go": b'package buildinfo\n\nvar Version = "0.4.0"\n'})
        head = release.git(mgr, "rev-parse", "HEAD")
        next_args = SimpleNamespace(**{**vars(with_branch), "manager": str(zip4)})
        # without the branch it is simply not released; with a branch that was not fetched, the message names both
        with self.assertRaisesRegex(ValueError, "has no tag v0.4.0"):
            release.public_sources(SimpleNamespace(**{**vars(args), "manager": str(zip4)}))
        with self.assertRaisesRegex(ValueError, "neither tag v0.4.0 nor refs/remotes/upstream/release/0.40"):
            release.public_sources(next_args)
        release.git(mgr, "update-ref", "refs/remotes/upstream/" + branch, head)
        got = release.public_sources(next_args)["manager"]
        self.assertEqual({k: got[k] for k in ("version", "tag", "commit", "tagged", "go")},
                         {"version": "0.4.0", "tag": "v0.4.0", "commit": head, "tagged": False, "go": "go1.26.5"})
        # the run that makes the draft (--require-tags; preflight and assemble both go through checked_sources) refuses it
        self.assertEqual(release.checked_sources(next_args)["manager"]["commit"], head)
        with self.assertRaisesRegex(ValueError, r"Not tagged yet: manager v0\.4\.0;"):
            release.checked_sources(SimpleNamespace(**{**vars(next_args), "require_tags": True}))
        release.checked_sources(SimpleNamespace(**{**vars(with_branch), "require_tags": True}))
        described = release.describe_sources(release.public_sources(next_args))
        self.assertIn(f"ModAVDManager v0.4.0 (NOT TAGGED YET: release branch head {head[:12]})", described)
        self.assertIn(f"ModAVDExtras v{EXTRAS_V} (with the MuMu shell),", described)
        # another build of it is refused as at a tag
        other = root / "other4" / zip4.name
        other.parent.mkdir()
        with zipfile.ZipFile(other, "w") as z:
            z.writestr("ModAVD.exe", b"gui4")
            z.writestr("tools/modavd.exe", b"local")
        with self.assertRaisesRegex(ValueError, "not the published one"):
            release.public_sources(SimpleNamespace(**{**vars(next_args), "manager": str(other)}))
        # the branch head must already be that version: checksums left from a tagged version do not make it one
        self.commit_files(mgr, {"internal/buildinfo/buildinfo.go": b'package buildinfo\n\nvar Version = "0.5.0"\n'})
        release.git(mgr, "update-ref", "refs/remotes/upstream/" + branch, release.git(mgr, "rev-parse", "HEAD"))
        with self.assertRaisesRegex(ValueError, r"buildinfo\.go at release/0\.40 \([0-9a-f]{12}\) says \['0\.5\.0'\], not 0\.4\.0"):
            release.public_sources(next_args)
        # once tagged, the tag is what counts, wherever the branch went since
        release.git(mgr, "tag", "v0.4.0", head)
        got = release.public_sources(next_args)["manager"]
        self.assertEqual((got["commit"], got["tagged"]), (head, True))
        # the checksums are read at that commit: what a later commit (the checkout's HEAD) lists does not count
        self.commit_files(mgr, {"release/0.4.0.SHA256SUMS.txt": self.sums_line(zip4.name, b"other").encode()})
        self.assertEqual(release.public_sources(next_args)["manager"]["commit"], head)
        # the extras library the same way: a branch head at EXTRAS_V whose checksums list the DLL. Without the
        # branch fetched and without the tag, nothing lists it
        release.git(extras, "tag", "-d", "v" + EXTRAS_V)
        with self.assertRaisesRegex(ValueError, "No tag of .* lists modavd_extras.dll"):
            release.public_sources(with_branch)
        ehead = release.git(extras, "rev-parse", "HEAD")
        release.git(extras, "update-ref", "refs/remotes/upstream/" + branch, ehead)
        got = release.public_sources(with_branch)["extras"]
        self.assertEqual((got["tag"], got["commit"], got["tagged"]), ("v" + EXTRAS_V, ehead, False))
        self.commit_files(extras, {"CMakeLists.txt": b"project(ModAVDExtras VERSION 9.9.9 LANGUAGES C)\n"})
        release.git(extras, "update-ref", "refs/remotes/upstream/" + branch, release.git(extras, "rev-parse", "HEAD"))
        # the version is the branch head's: a DLL of the version before is not taken from an older tag then
        with self.assertRaisesRegex(ValueError, r"no release/9\.9\.9\.SHA256SUMS\.txt at [0-9a-f]{40}"):
            release.public_sources(with_branch)
        release.git(extras, "tag", "v" + EXTRAS_V, ehead)
        with self.assertRaisesRegex(ValueError, r"no release/9\.9\.9\.SHA256SUMS\.txt"):
            release.public_sources(with_branch)
        self.commit_files(extras, {"CMakeLists.txt": b"cmake_minimum_required(VERSION 3.20)\n"})
        release.git(extras, "update-ref", "refs/remotes/upstream/" + branch, release.git(extras, "rev-parse", "HEAD"))
        with self.assertRaisesRegex(ValueError, r"CMakeLists\.txt at release/0\.40 \([0-9a-f]{12}\) says no version"):
            release.public_sources(with_branch)

    def test_extras_dll_checked_against_its_tag(self):
        """Without the release branch, the extras DLL of a release is found by the tag of ModAVDExtras whose checksums
        list it, as the IME APK is: nothing in ModAVD pins its version or hash."""
        root = self.folder()
        args = self.public_repos(root)
        version, tag, extras = EXTRAS_V, "v" + EXTRAS_V, root / "extras"
        own = release.public_sources(args)
        self.assertEqual({k: own["extras"][k] for k in ("version", "tag", "sha256")},
                         {"version": version, "tag": tag, "sha256": hashlib.sha256(b"dll").hexdigest()})
        self.assertEqual(own["extras"]["commit"], release.git(extras, "rev-parse", tag))
        self.assertTrue(own["extras"]["tagged"])
        # the MuMu shell is checked against the same list, at the same commit
        self.assertEqual(own["extras"]["files"], {release.EXTRAS_DLL: hashlib.sha256(b"dll").hexdigest(),
                                                  release.MUMU_SHIM: hashlib.sha256(b"shim").hexdigest()})
        self.assertIn(f"ModAVDExtras {tag} (with the MuMu shell),", release.describe_sources(own))
        without_shim = release.public_sources(SimpleNamespace(**{**vars(args), "mumu_shim": None}))["extras"]
        self.assertEqual(without_shim["files"], {release.EXTRAS_DLL: hashlib.sha256(b"dll").hexdigest()})
        self.assertIn(f"ModAVDExtras {tag},", release.describe_sources({**own, "extras": without_shim}))
        self.assertIsNone(release.public_sources(SimpleNamespace(**{**vars(args), "extras_dll": None, "mumu_shim": None}))["extras"])
        with self.assertRaisesRegex(ValueError, "-MumuShim goes with -ExtrasDll"):
            release.public_sources(SimpleNamespace(**{**vars(args), "extras_dll": None}))
        # a shell that is not the published one: another build, or AUTO-MAS' own copy
        other_shim = root / "local/external_renderer_ipc.dll"
        other_shim.parent.mkdir()
        other_shim.write_bytes(b"AUTO-MAS copy")
        with self.assertRaisesRegex(ValueError, f"not the published external_renderer_ipc.dll: SHA-256 {release.sha(other_shim)}"):
            release.public_sources(SimpleNamespace(**{**vars(args), "mumu_shim": str(other_shim)}))
        # the shell of another ModAVDExtras commit: listed by a later commit's checksums, not by the tag's
        self.commit_files(extras, {f"release/{version}.SHA256SUMS.txt": (self.sums_line("external_renderer_ipc.dll", b"AUTO-MAS copy") +
                                                                       self.sums_line("modavd_extras.dll", b"dll")).encode()})
        with self.assertRaisesRegex(ValueError, "not the published external_renderer_ipc.dll"):
            release.public_sources(SimpleNamespace(**{**vars(args), "mumu_shim": str(other_shim)}))
        # a release whose checksums do not list the shell at all
        noshim = root / "noshim"
        self.commit_files(noshim, {"CMakeLists.txt": f"project(ModAVDExtras VERSION {version} LANGUAGES C)\n".encode(),
                                   f"release/{version}.SHA256SUMS.txt": self.sums_line("modavd_extras.dll", b"dll").encode()}, tag)
        with self.assertRaisesRegex(ValueError, "not the published external_renderer_ipc.dll: .* lists None"):
            release.public_sources(SimpleNamespace(**{**vars(args), "extras_repo": str(noshim)}))
        self.assertEqual(release.public_sources(SimpleNamespace(**{**vars(args), "extras_repo": str(noshim), "mumu_shim": None}))
                         ["extras"]["files"], {release.EXTRAS_DLL: hashlib.sha256(b"dll").hexdigest()})
        other_shim.unlink()
        other_shim.parent.rmdir()
        # a local build is not the published DLL (another MSVC gives other bytes)
        local = root / "local/modavd_extras.dll"
        local.parent.mkdir()
        local.write_bytes(b"local build")
        nosums = root / "nosums"
        self.commit_files(nosums, {"CMakeLists.txt": f"project(ModAVDExtras VERSION {version} LANGUAGES C)\n".encode()}, tag)
        for change, message in [({"extras_dll": str(local)}, f"No tag of .* lists modavd_extras.dll \\(SHA-256 {release.sha(local)}\\)"),
                                ({"extras_repo": None}, "needs the ModAVDExtras checkout"),
                                # not released yet, or the tags not fetched
                                ({"extras_repo": str(root / "ime")}, "No tag of .* lists modavd_extras.dll"),
                                ({"extras_repo": str(nosums)}, "No tag of .* lists modavd_extras.dll")]:
            with self.assertRaisesRegex(ValueError, message):
                release.public_sources(SimpleNamespace(**{**vars(args), **change}))
        # the release takes the tag, not HEAD
        self.commit_files(extras, {"src/core.c": b"int y;\n"})
        self.assertEqual(release.public_sources(args)["extras"]["commit"], own["extras"]["commit"])
        # of several tags, the one whose checksums list this DLL; its version is the one recorded
        self.commit_files(extras, {"CMakeLists.txt": b"project(ModAVDExtras VERSION 0.3.0 LANGUAGES C)\n",
                                   "release/0.3.0.SHA256SUMS.txt": (self.sums_line("external_renderer_ipc.dll", b"shim3") +
                                                                    self.sums_line("modavd_extras.dll", b"dll3")).encode()}, "v0.3.0")
        self.assertEqual(release.public_sources(args)["extras"]["tag"], tag)
        dll3, shim3 = root / "v3/modavd_extras.dll", root / "v3/external_renderer_ipc.dll"
        dll3.parent.mkdir()
        dll3.write_bytes(b"dll3")
        shim3.write_bytes(b"shim3")
        got = release.public_sources(SimpleNamespace(**{**vars(args), "extras_dll": str(dll3), "mumu_shim": str(shim3)}))["extras"]
        self.assertEqual((got["version"], got["tag"], got["commit"]), ("0.3.0", "v0.3.0", release.git(extras, "rev-parse", "v0.3.0")))
        # the shell of another version than the DLL is refused
        with self.assertRaisesRegex(ValueError, "not the published external_renderer_ipc.dll"):
            release.public_sources(SimpleNamespace(**{**vars(args), "extras_dll": str(dll3)}))

    def test_launcher_pins_agree_across_packages(self):
        pin = release.launcher_pin()
        mac = release.load(release.REPO / "ports/macos/components.lock.json")["components"]["launcher"]
        self.assertEqual(mac["package"], release.LAUNCHER_PACKAGE)
        self.assertEqual(mac["version"], pin["version"])
        self.assertEqual(mac["versionCode"], pin["version_code"])
        self.assertEqual(mac["filename"], pin["filename"])
        self.assertEqual(mac["sourceCommit"], pin["commit"])
        self.assertEqual(mac["sha256"], release.read_sums(release.COMPONENT_SUMS)["components/" + pin["filename"]])
        self.assertEqual(mac["licenseSha256"], release.LAUNCHER_MIT)
        self.assertEqual(release.sha(release.REPO / "ports/macos/licenses" / mac["licenseFile"]), release.LAUNCHER_MIT)

    def test_macos_optional_launcher_checks_manager_revision(self):
        spec = importlib.util.spec_from_file_location("macos_package", release.REPO / "ports/macos/package.py")
        mac = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mac)
        root = self.folder()
        repo, apk = root / "manager", root / mac.LAUNCHER["filename"]
        with zipfile.ZipFile(apk, "w") as archive:
            archive.writestr("classes.dex", b"fixture")
        with mock.patch.dict(mac.LAUNCHER, sha256=release.sha(apk), size=apk.stat().st_size):
            path = "internal/root/root.go"
            source = (f'package root\nconst (\n LauncherPackage = "com.modavd.applist"\n'
                      f' LauncherAPKName = "{apk.name}"\n LauncherVersion = "{mac.LAUNCHER["version"]}"\n'
                      f' LauncherVersionCode = {mac.LAUNCHER["versionCode"]}\n'
                      f' LauncherAPKSize = {apk.stat().st_size}\n)\n').encode()
            self.commit_files(repo, {path: source})
            supported = release.git(repo, "rev-parse", "HEAD")
            self.commit_files(repo, {path: b'package root\nconst LauncherPackage = "de.jrpie.android.launcher"\n'})
            legacy = release.git(repo, "rev-parse", "HEAD")
            mac.check_optional_launcher(None, repo, legacy)
            with self.assertRaisesRegex(ValueError, "LauncherPackage"):
                mac.check_optional_launcher(apk, repo, legacy)
            # HEAD still points to the old Manager. Only the receipt's exact revision can decide.
            mac.check_optional_launcher(apk, repo, supported)
            with mock.patch.dict(mac.LAUNCHER, versionCode=mac.LAUNCHER["versionCode"] + 1), \
                    self.assertRaisesRegex(ValueError, "LauncherVersionCode"):
                mac.check_optional_launcher(apk, repo, supported)

    def test_launcher_source_and_manager_use_the_same_release(self):
        root = self.folder()
        args = self.public_repos(root)
        name = "com.modavd.applist_2.apk"
        apk = root / name
        apk.write_bytes(b"launcher")
        sums = root / "components.SHA256SUMS.txt"
        sums.write_text(self.sums_line("components/" + name, apk.read_bytes()), encoding="utf-8")
        src = root / "launcher"
        xml = (b'<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="com.modavd.applist" '
               b'android:versionCode="2" android:versionName="1.1.0"/>')
        self.commit_files(src, {"launcher/AndroidManifest.xml": xml,
                                "launcher/src/com/modavd/applist/MainActivity.java": b"class MainActivity {}\n",
                                "release/1.1.0.SHA256SUMS.txt": self.sums_line(name, apk.read_bytes()).encode()})
        pin = root / "launcher.json"
        commit = release.git(src, "rev-parse", "HEAD")
        valid = {"version": "1.1.0", "version_code": 2, "commit": commit}
        release.save(pin, valid)
        args.apk = str(apk)
        with mock.patch.object(release, "LAUNCHER_PIN", pin), mock.patch.object(release, "COMPONENT_SUMS", sums):
            with self.assertRaisesRegex(ValueError, "LauncherRepo"):
                release.launcher_source(args)
            args.launcher_repo = str(src)
            # A different HEAD must not change the snapshot or its archived sources.
            self.commit_files(src, {"launcher/AndroidManifest.xml": xml.replace(b"1.1.0", b"2.0.0")})
            own = release.public_sources(args)
            self.assertEqual(own["launcher"], {**valid, "repo": str(src.resolve()), "filename": name,
                                               "size": len(b"launcher"), "sha256": release.sha(apk)})
            self.assertIn("ModAVDLauncher 1.1.0", release.describe_sources(own))
            self.assertIn("应用列表桌面 1.1.0", release.render_components("0.50.0", "0.50.0", own))
            self.assertIn("app list launcher 1.1.0", release.render_components("0.50.0", "0.50.0", own, True))
            self.assertIn(commit, release.own_sources_text(own))
            release.check_tagged(SimpleNamespace(require_tags=True), own)
            for key, bad in [("version", "1.1.1"), ("version_code", 1), ("commit", "main"),
                             ("commit", release.git(src, "rev-parse", "HEAD"))]:
                release.save(pin, {**valid, key: bad})
                with self.assertRaises(ValueError):
                    release.launcher_source(args)
            release.save(pin, valid)
            apk.write_bytes(b"modified")
            with self.assertRaisesRegex(ValueError, "pinned SHA-256"):
                release.launcher_source(args)
            sums.write_text(self.sums_line("components/" + name, apk.read_bytes()), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "ModAVDLauncher"):
                release.launcher_source(args)
            for key, wrong in [("filename", "old.apk"), ("version_code", 1), ("version", "1.0.0"), ("size", 1)]:
                with self.assertRaisesRegex(ValueError, "ModAVDManager"):
                    release.check_manager_launcher(own["manager"], {**own["launcher"], key: wrong})

    def test_pinned_components_land_at_their_package_paths(self):
        """assemble copies the APKs, the capture library and the MuMu shell to their package paths, and checks each
        copy again: the ModAVDExtras files against what public_sources recorded."""
        root = self.folder()
        args = self.public_repos(root)
        own = release.public_sources(args)
        launcher = root / "com.modavd.applist_2.apk"
        launcher.write_bytes(b"launcher")
        args.apk = str(launcher)
        pins = root / "components.SHA256SUMS.txt"
        pins.write_text("".join(f"{release.sha(Path(src))}  {rel}\n" for rel, src in [
            ("components/" + launcher.name, launcher), ("components/" + release.IME_APK, args.ime_apk)]), encoding="utf-8")
        dest = root / "tree"
        release.copy_pinned_components(args, own, dest, pins)
        got = sorted(p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file())
        self.assertEqual(got, sorted(["components/" + launcher.name, "components/modavd-ime.apk",
                                      "extras/modavd_extras.dll", "mumu-shim/shell/sdk/external_renderer_ipc.dll"]))
        self.assertEqual((dest / "mumu-shim/shell/sdk/external_renderer_ipc.dll").read_bytes(), b"shim")
        self.assertEqual((dest / "extras/modavd_extras.dll").read_bytes(), b"dll")
        # what public_sources recorded is what the copy must be
        for rel in [release.EXTRAS_DLL, release.MUMU_SHIM]:
            changed = {**own, "extras": {**own["extras"], "files": {**own["extras"]["files"], rel: "0" * 64}}}
            with self.assertRaisesRegex(ValueError, f"{re.escape(rel)} in the package differs"):
                release.copy_pinned_components(args, changed, root / ("tree-" + Path(rel).stem), pins)

    def test_own_sources_archive_has_license_notice_and_public_repos(self):
        """modavd-src has LICENSE and NOTICE (from this repository's HEAD) at its root, then each public repository as
        published under its own folder (only bridge/ and prefetch/ of ModAVD), and comes out byte for byte the same twice."""
        path = self.folder()
        own = release.public_sources(self.public_repos(path))
        launcher = path / "launcher"
        self.commit_files(launcher, {"LICENSE": b"MIT\n", "launcher/AndroidManifest.xml": b"<manifest/>\n"})
        own["launcher"] = {"commit": release.git(launcher, "rev-parse", "HEAD"), "repo": str(launcher),
                           "version": "1.1.0", "filename": "com.modavd.applist_2.apk"}
        self.commit_files(launcher, {"later.txt": b"not part of this release"})
        results = []
        for n in "ab":
            (path / n / "source").mkdir(parents=True)
            try:
                results.append(release.own_sources(path / n, path / n / "source", own))
            except ValueError as e:
                if "Uncommitted changes" not in str(e):
                    raise
                self.skipTest("LICENSE / NOTICE of modavd-src have uncommitted changes; commit, then run again")
        a, b = results
        self.assertEqual(a, b)
        with tarfile.open(path / "a/source" / release.OWN_SOURCES_NAME) as tar:
            names = tar.getnames()
            license = tar.extractfile("modavd-src/LICENSE").read()
            notice = tar.extractfile("modavd-src/NOTICE").read().decode("utf-8")
            rc = tar.extractfile("modavd-src/ModAVD/bridge/nbshim/modavd_bridge.rc").read()
        self.assertEqual(hashlib.sha256(license).hexdigest(), release.AGPL_SHA256)
        for text in ["AGPL-3.0-or-later", "ModAVDManager/internal/avd/testdata/instances_ref.py", "native_bridge.h", "LLVM-exception",
                     "https://github.com/ModAVD/ModAVDManager", "https://github.com/ModAVD/ModAVDHostIME",
                     "https://github.com/ModAVD/ModAVD/tree/main/bridge", "https://github.com/ModAVD/ModAVD/tree/main/package",
                     "https://github.com/ModAVD/ModAVD/tree/main/prefetch",
                     # ModAVDExtras is the exception to the AGPL: LGPL, with its own texts
                     "https://github.com/ModAVD/ModAVDExtras", "LGPL-3.0-or-later", "ModAVDExtras/LICENSE", "ModAVDExtras/COPYING"]:
            self.assertIn(text, notice)
        self.assertEqual(names[:2], ["modavd-src/LICENSE", "modavd-src/NOTICE"])
        self.assertIn("ModAVDLauncher/LICENSE", notice)
        self.assertIn("modavd-src/ModAVDLauncher/launcher/AndroidManifest.xml", names)
        self.assertNotIn("modavd-src/ModAVDLauncher/later.txt", names)
        self.assertNotIn("ModAVDLauncher", release.own_sources_text({k: v for k, v in own.items() if k != "launcher"}))
        for name in ["modavd-src/ModAVDManager/go.mod", "modavd-src/ModAVDManager/main_test.go",
                     "modavd-src/ModAVDHostIME/ime/AndroidManifest.xml", "modavd-src/ModAVD/bridge/nbshim/jni/native_bridge_shim.cc",
                     "modavd-src/ModAVD/prefetch/src/prefetch.c",
                     "modavd-src/ModAVDExtras/CMakeLists.txt", "modavd-src/ModAVDExtras/LICENSE", "modavd-src/ModAVDExtras/COPYING"]:
            self.assertIn(name, names)
        self.assertFalse([n for n in names if n.startswith(("modavd-src/ModAVD/package", "modavd-src/ModAVD/README"))])
        self.assertEqual(rc, b"service modavd\r\n")
        text = release.own_sources_text(own)
        for part in ["ModAVDManager v0.2.0", "ModAVDManager-0.2.0-win-x64.zip", "Go go1.26.5", "ModAVDHostIME v1.0.0",
                     own["modavd"]["commit"][:12], f"ModAVDExtras v{EXTRAS_V}（提交 {own['extras']['commit'][:12]}），即它的 Release",
                     "LGPL-3.0-or-later"]:
            self.assertIn(part, text)
        self.assertNotIn("{", text)
        self.assertIn("extras\\modavd_extras.dll（截图库）和 mumu-shim\\shell\\sdk\\external_renderer_ipc.dll（MuMu 兼容外壳）", text)
        self.assertIn("Release 附件 modavd_extras.dll、external_renderer_ipc.dll 的源码", text)
        # without the shell (or a snapshot from before it), the text names the capture library only
        for extras in [{**own["extras"], "files": {release.EXTRAS_DLL: own["extras"]["sha256"]}},
                       {k: v for k, v in own["extras"].items() if k != "files"}]:
            plain = release.own_sources_text({**own, "extras": extras})
            self.assertNotIn("mumu-shim", plain)
            self.assertNotIn("external_renderer_ipc", plain)
            self.assertIn("Release 附件 modavd_extras.dll 的源码", plain)
        self.assertIn("mumu-shim\\shell\\sdk\\external_renderer_ipc.dll", notice)
        self.assertNotIn("ModAVDHostIME", release.own_sources_text({**own, "ime": None}))
        self.assertNotIn("ModAVDExtras", release.own_sources_text({**own, "extras": None}))
        # an older snapshot without the key
        self.assertNotIn("ModAVDExtras", release.own_sources_text({k: v for k, v in own.items() if k != "extras"}))
        # tagged or not yet, the text is the same: the package does not change when the tag is made
        pending = {**own, "manager": {**own["manager"], "tagged": False}, "extras": {**own["extras"], "tagged": False}}
        self.assertEqual(release.own_sources_text(pending), text)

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
        self.assertEqual(release.render_components("0.42.0", "0.42.0", None), "组件：模拟器 0.42.0（本版更新）。")
        self.assertEqual(release.render_components("0.42.1", "0.42.0", None), "组件：模拟器 0.42.0。")
        self.assertEqual(release.render_components("0.41.1", 41, None), "组件：模拟器 0.41.0。")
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
                                                     "community_flutter": {"repo": release.FLUTTER_REPO, "tag": "v1-beta",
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
        for part in ("ModAVD/ModAVD-FlutterUI/tree/v1-beta", release.FLUTTER_EXE, "ui/flutter/", "flutter.zip", "9" * 64):
            self.assertIn(part, sources)
        for name, revision in [("manifest-mas36.xml", s["head"]), ("manifest-aosp-base.xml", s["base"])]:
            text = (out / "source" / name).read_text(encoding="utf-8")
            self.assertIn("补丁系列 patches/example/mas35 =", text)
            self.assertNotIn("patches/example/mas34", text)
            self.assertNotIn("patches/example/mas36", text)
            self.assertEqual(ET.fromstring(text).find("project").get("revision"), revision)
        self.assertEqual(release.sha(out / "source/unchanged.tar.xz"), release.sha(payload))

    def test_sources_mas30_repack_includes_installer_source(self):
        """A mas30 repack carrying InstallerX-Revived still reuses and verifies baseline sources, and also bundles
        the pinned InstallerX-Revived source archive and appends its entry to SOURCES.txt."""
        root = self.folder()
        tools, baseline, out, ix_repo = [root / name for name in ["tools", "baseline", "out", "installerx"]]
        self.commit_files(ix_repo, {"LICENSE": b"GPL-3.0\n", "app/build.gradle.kts": b"plugins {}\n"}, "26.09")
        ix_commit = release.git(ix_repo, "rev-parse", "26.09^{commit}")
        archive_name = f"InstallerX-Revived-26.09-{ix_commit[:12]}.tar.xz"
        manifest_xml = '<manifest>\n  <project path="external/example" revision="' + ("a" * 40) + '"/>\n</manifest>\n'
        manifest = root / "manifest-mas30.xml"
        manifest.write_text(manifest_xml, encoding="utf-8")
        (tools / "config").mkdir(parents=True)
        (tools / "config/source-projects.txt").write_text("", encoding="utf-8")
        (baseline / "source").mkdir(parents=True)
        payload = baseline / "source/unchanged.tar.xz"
        payload.write_bytes(b"unchanged mas30 source archive")
        base_manifest = baseline / "source/manifest-mas30.xml"
        base_manifest.write_text(manifest_xml, encoding="utf-8")
        base_sources = baseline / "source/SOURCES.txt"
        base_sources.write_text("1. baseline mas30 sources\n", encoding="utf-8")
        sums = "".join(f"{release.sha(p)}  {p.name}\n" for p in [payload, base_manifest, base_sources])
        (tools / "config/mas30.SHA256SUMS.txt").write_text(sums, encoding="utf-8")
        (baseline / "SHA256SUMS-sources.txt").write_text(sums, encoding="utf-8")
        snapshot = {
            "build": "mas30", "version": "0.30.1", "upstream": "37.2.10", "series": [],
            "manifest_xml": manifest_xml,
            "own": {"installer": {
                "repo": str(ix_repo.resolve()), "version": "26.09", "tag": "26.09", "commit": ix_commit,
                "archive": archive_name, "asset": "InstallerX-Revived-online-26.09.apk",
                "url": "https://github.com/wxxsfxyzm/InstallerX-Revived",
            }},
        }
        # baseline SOURCES.txt hash verification is preserved before rewriting
        out_bad = root / "out-bad"
        release.save(out_bad / "snapshot.json", snapshot)
        base_sources.write_text("tampered baseline\n", encoding="utf-8")
        with (mock.patch.object(release, "REPO", tools), mock.patch.object(release, "HERE", tools),
              mock.patch.object(release, "MANIFEST_MAS30", manifest)):
            with self.assertRaisesRegex(ValueError, "Reused source hash differs: SOURCES.txt"):
                release.sources(SimpleNamespace(output=str(out_bad), baseline=str(baseline)))
        base_sources.write_text("1. baseline mas30 sources\n", encoding="utf-8")

        release.save(out / "snapshot.json", snapshot)
        with (mock.patch.object(release, "REPO", tools), mock.patch.object(release, "HERE", tools),
              mock.patch.object(release, "MANIFEST_MAS30", manifest)):
            release.sources(SimpleNamespace(output=str(out), baseline=str(baseline)))
        self.assertEqual(release.sha(out / "source/unchanged.tar.xz"), release.sha(payload))
        self.assertEqual(release.sha(out / "source/manifest-mas30.xml"), release.sha(base_manifest))
        ix_archive = out / "source" / archive_name
        self.assertTrue(ix_archive.is_file())
        with tarfile.open(ix_archive) as tar:
            self.assertIn("InstallerX-Revived-26.09/LICENSE", tar.getnames())
            self.assertIn("InstallerX-Revived-26.09/app/build.gradle.kts", tar.getnames())
        sources_txt = (out / "source/SOURCES.txt").read_text(encoding="utf-8")
        for part in ["1. baseline mas30 sources", "6. 第三方应用组件", archive_name, ix_commit[:12],
                     "components\\installerx-revived.apk", "InstallerX-Revived-online-26.09.apk", "GPL-3.0-only"]:
            self.assertIn(part, sources_txt)
        assets_log = release.load(out / "logs/source-assets.json")
        self.assertIn(archive_name, [e["file"] for e in assets_log if e["action"] == "archived"])
        self.assertIn("unchanged.tar.xz", [e["file"] for e in assets_log if e["action"] == "reused"])

    def test_annotated_manifest_mas36(self):
        root = self.folder()
        published = release.REPO / "manifests/manifest-mas36.xml"
        expected = ET.fromstring(published.read_bytes())
        revisions = {p.get("path"): p.get("revision") for p in expected.findall("project")}
        recorded = release.load(release.REPO / "patches/series.json")
        # Reconstruct the committed build input. snapshot_data gives every series the current build's directory.
        series = []
        for s in release.load(HERE / "config/mas30.json")["series"]:
            actual = next(r for r in recorded if (r["repo"], r["base"], r["head"]) ==
                          (s["repo"], s["base"], revisions[s["repo"]]))
            series.append({**actual, "dir": s["dir"].split("/")[0] + "/mas36"})
        tracked = [published, release.REPO / "patches/series.json"]
        tracked += sorted((release.REPO / "release").glob("0.36.0.*"))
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
        manifests = [("manifest-mas36.xml", expected), ("manifest-aosp-base.xml", base)]
        directories = {s["repo"]: s["dir"] for s in recorded if any(
            (s["repo"], s["base"], s["head"]) == (r["repo"], r["base"], r["head"]) for r in series)}
        self.assertEqual(directories, {"external/qemu": "qemu/mas36", "hardware/google/gfxstream": "gfxstream/mas35",
                                       "external/crashpad": "crashpad/module-version22"})
        for name, tree in manifests:
            text = release.annotated_manifest(template, tree, "mas36", series, "37.2.10", recorded)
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
        self.assertEqual(check({"incoming/README.md": b"x", "incoming/fix-a/0001-fix.patch": good,
                                "incoming/fix-a/tests/probe.py": b"x"}), 1)
        self.assertEqual(check({}), 0)
        bad = [{"incoming/fix-a/notes.txt": b"x"},
               {"incoming/0001-fix.patch": good},
               {"incoming/fix-a/0001-fix.patch": b"not a patch"},
               {"incoming/fix-a/0001-fix.patch": self.commit_patch(root / "src", "f.txt", "2\n", "local", "W <w@localhost>")},
               {"incoming/fix-a/0001-fix.patch": self.commit_patch(root / "src", "f.txt", "3\n", "x\n\nCo-authored-by: S <s@example.com>", self.CONTRIBUTOR)},
               {"incoming/fix-a/0001-fix.patch": self.commit_patch(root / "src", "f.txt", "4\n", "x", "名" * 21 + " <1+b@users.noreply.github.com>")}]
        for files in bad:
            with self.assertRaises(ValueError, msg=str(list(files))):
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
        for rel, data in {"README.md": b"# ModAVD\n", "patches/BASE.md": b"x\n", "incoming/fix-a/0001-fix.patch": outside,
                          "incoming/fix-b/0001-fix.patch": rebased, "incoming/fix-b/tests/probe.py": b"x",
                          "incoming/fix-c/0001-fix.patch": never}.items():
            (pub / rel).parent.mkdir(parents=True, exist_ok=True)
            (pub / rel).write_bytes(data)
        release.git(pub, "init", "-q")
        release.git(pub, "add", "-A")
        release.git(pub, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "merged")
        args = SimpleNamespace(output=str(out), repository=str(pub), keep_incoming=[])
        with self.assertRaises(ValueError):
            release.incoming(args)
        self.assertTrue((pub / "incoming/fix-a").exists())
        release.incoming(SimpleNamespace(output=str(out), repository=str(pub), keep_incoming=["fix-c"]))
        log = {e["topic"]: e for e in release.load(out / "logs/incoming.json")}
        self.assertEqual((log["fix-a"]["matched_by"], log["fix-b"]["matched_by"]), ("patch-id", "author+subject"))
        self.assertTrue(log["fix-c"]["kept"])
        self.assertEqual(release.load(out / "logs/incoming-author-subject.json"), [log["fix-b"]])
        self.assertEqual([p.name for p in (pub / "incoming").iterdir()], ["fix-c"])
        self.assertEqual(sorted(release.git(pub, "diff", "--cached", "--name-only").splitlines()),
                         ["incoming/fix-a/0001-fix.patch", "incoming/fix-b/0001-fix.patch", "incoming/fix-b/tests/probe.py"])

    def next_incoming_fixture(self, root, *, missing=False, duplicate=False, classic_fragment=False):
        pub, src, out = root / "pub", root / "src", root / "out"
        classic = self.commit_patch(src, "classic.txt", "classic\n", "classic topic", self.CONTRIBUTOR)
        engine = self.commit_patch(src, "engine.txt", "engine\n", "engine topic", self.CONTRIBUTOR)
        window = self.commit_patch(src, "window.txt", "window\n", "window topic", self.CONTRIBUTOR)
        other = self.commit_patch(src, "other.txt", "other\n", "unselected topic", self.CONTRIBUTOR)
        goldfish = {"dir": "next/goldfish/17124834", "repo": release.NEXT_PATCH_REPOS["goldfish"],
                    "base": "a" * 40, "tree": "b" * 40, "count": 1}
        classic_group = {"dir": "qemu/0.53.0", "repo": window_source.QEMU, "tree": "c" * 40, "count": 1}
        records = [goldfish, classic_group]
        files = {"README.md": b"# ModAVD\n", "patches/BASE.md": release.PATCH_SERIES.with_name("BASE.md").read_bytes(),
                 f"patches/{goldfish['dir']}/0001-engine.patch": engine,
                 f"patches/{classic_group['dir']}/0001-classic.patch": classic,
                 "incoming/classic-only/0001-classic.patch": classic,
                 "incoming/engine/0001-engine.patch": engine,
                 "incoming/window/0001-window.patch": window}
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
                files["incoming/window-reuse/0001-gfxstream.patch"] = patch
        # A registered, unselected window group must never discharge an incoming requirement.
        records.append({"dir": "window/qemu/0.54.0", "repo": window_source.QEMU, "tree": "e" * 40, "count": 1})
        files["patches/window/qemu/0.54.0/0001-window.patch"] = window
        files["patches/series.json"] = json.dumps(records).encode()
        if classic_fragment:
            fragment = "changelog.d/hold-classic.fix.md"
            # Intro with only the Classic topic and its fragment; the rest of the package comes later.
            self.commit_files(pub, {"incoming/classic-only/0001-classic.patch":
                                    files.pop("incoming/classic-only/0001-classic.patch"),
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
        args = [shutil.which("pwsh"), "-NoProfile", "-File", str(wrapper), "-Release", str(HERE / "release.ps1"),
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
        self.assertEqual(log["classic-only"], {"topic": "classic-only", "kept": True,
                                               "reason": "classic-series-not-shipped"})
        self.assertEqual(log["window"]["in"], "window/qemu/1.0.0/0001-qemu.patch")
        self.assertEqual(log["engine"]["in"], "next/goldfish/17124834/0001-engine.patch")
        self.assertEqual(log["window-reuse"]["in"], "gfxstream/0.53.0/0001-gfxstream.patch")
        self.assertEqual(release.git(pub, "diff", "--cached", "--name-only").splitlines(),
                         ["incoming/engine/0001-engine.patch", "incoming/window-reuse/0001-gfxstream.patch",
                          "incoming/window/0001-window.patch"])
        self.assertTrue((pub / "incoming/classic-only/0001-classic.patch").is_file())

    @unittest.skipUnless(shutil.which("pwsh"), "needs pwsh")
    def test_incoming_next_only_step_rejects_missing_or_ambiguous_selected_topic(self):
        root = self.folder()
        for case, flags, expected in (("missing", {"missing": True}, "window/0001-window.patch"),
                                      ("duplicate", {"duplicate": True}, "engine/0001-engine.patch")):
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
        self.assertIn("window/0001-window.patch", got.stdout)
        self.assertEqual(release.git(pub, "status", "--porcelain"), "")

    @unittest.skipUnless(shutil.which("pwsh"), "needs pwsh")
    def test_incoming_next_only_rejects_cross_paired_classic_patches(self):
        root = self.folder()
        pub, src, out = self.next_incoming_fixture(root)
        old = (pub / "incoming/classic-only/0001-classic.patch").read_bytes()
        new = self.commit_patch(src, "classic-second.txt", "second\n", "another classic title", self.CONTRIBUTOR)
        first_id_wrong_title = old.replace(b"Subject: [PATCH] classic topic", b"Subject: [PATCH] another classic title")
        self.assertNotEqual(first_id_wrong_title, old)
        self.assertEqual(release.patch_identity(first_id_wrong_title), release.patch_identity(old))
        group = "patches/qemu/0.53.0"
        self.commit_files(pub, {f"{group}/0001-classic.patch": first_id_wrong_title,
                                f"{group}/0002-classic.patch": new,
                                "incoming/classic-only/0002-classic.patch": new})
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
        args = SimpleNamespace(output=out, repository=pub, next_only=True, keep_incoming=["classic-only"],
                               require_planned_incoming=True)
        release.incoming(args)
        log = {e["topic"]: e for e in release.load(out / "logs/incoming.json")}
        self.assertEqual(log["classic-only"], {"topic": "classic-only", "kept": True})
        self.assertTrue((pub / "incoming/classic-only/0001-classic.patch").is_file())
        changes, _ = release.new_fragments(pub, "HEAD", "ModAVD/ModAVD", version="1.0.0",
                                          keep_incoming={"classic-only"})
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
        collect = [shutil.which("pwsh"), "-NoProfile", "-File", str(HERE / "collect-changelog.ps1"),
                   "-Build", "0.53", "-Version", "1.0.0", "-Repository", str(pub), "-Python", sys.executable,
                   "-Changelog", str(log), "-NextOnly", "-MinUpdater", "0.54.0", "-MinAutoMas", "5.9.0-beta.1"]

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

        self.assertFalse(any("Deferred Classic fix" in note for note in collect_notes("-KeepIncoming", "classic-only")))
        got = self.run_incoming_stage(root, pub, out, next_only=True, keep=("classic-only",))
        self.assertEqual(got.returncode, 0, got.stdout)
        holds = {e["topic"]: e for e in release.load(out / "logs/incoming.json")}
        self.assertEqual(holds["classic-only"], {"topic": "classic-only", "kept": True})
        self.assertTrue((pub / "incoming/classic-only/0001-classic.patch").is_file())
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
        got = self.run_incoming_stage(root, pub, out, next_only=True, keep=("classic-only",))
        self.assertEqual(got.returncode, 0, got.stdout)
        self.assertTrue((pub / "incoming/classic-only/0001-classic.patch").is_file())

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
        self.assertEqual(json.loads(got.getvalue()), [{"topic": "classic-only",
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
        group = "next/qemu/17124834"
        row = {"dir": group, "repo": release.NEXT_PATCH_REPOS["qemu"], "base": "2" * 40, "tree": "6" * 40}
        series = release.load(pub / "patches/series.json") + [row | {"count": 1}]
        self.commit_files(pub, {f"patches/{group}/0001-icon.patch": icon,
                                "incoming/next-qemu-icon/0001-icon.patch": icon,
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
        self.assertEqual(log["classic-only"]["in"], "qemu/0.53.0/0001-classic-topic.patch")
        self.assertEqual(log["engine"]["in"], "next/goldfish/17124834/0001-engine.patch")
        self.assertEqual(log["next-qemu-icon"]["in"], "next/qemu/17124834/0001-icon.patch")
        self.assertEqual(log["window"]["in"], "window/qemu/1.0.0/0001-qemu.patch")
        # This source group is both a Classic export and a window input. It is not an ambiguous two-match.
        self.assertEqual(log["window-reuse"]["in"], "gfxstream/0.53.0/0001-gfxstream.patch")
        self.assertEqual(release.load(out / "logs/incoming-author-subject.json"), [])
        self.assertEqual(sorted(release.git(pub, "diff", "--cached", "--name-only").splitlines()),
                         ["incoming/classic-only/0001-classic.patch", "incoming/engine/0001-engine.patch",
                          "incoming/next-qemu-icon/0001-icon.patch", "incoming/window-reuse/0001-gfxstream.patch",
                          "incoming/window/0001-window.patch"])

    @unittest.skipUnless(shutil.which("pwsh"), "needs pwsh")
    def test_incoming_dual_step_rejects_unselected_window_and_preserves_a_hold(self):
        root = self.folder()
        for case, keep in (("reject", ()), ("hold", ("window",))):
            with self.subTest(case=case):
                sub = root / case
                pub, out = self.dual_incoming_fixture(sub, missing=True)
                got = self.run_incoming_stage(sub, pub, out, next_only=False, emu_src=sub, keep=keep)
                self.assertTrue((pub / "incoming/window/0001-window.patch").is_file())
                if keep:
                    self.assertEqual(got.returncode, 0, got.stdout)
                    log = {e["topic"]: e for e in release.load(out / "logs/incoming.json")}
                    self.assertEqual(log["window"], {"topic": "window", "kept": True})
                    self.assertFalse((pub / "incoming/engine").exists())
                else:
                    self.assertNotEqual(got.returncode, 0, got.stdout)
                    self.assertIn("window/0001-window.patch", got.stdout)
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
        self.commit_files(pub, {"incoming/branding/0001.patch": icon, "incoming/input/0001.patch": window,
                                "incoming/windows-next-qemu-misleading-name/0001.patch": unknown})
        subdir = pub / "incoming"
        got = self.run_incoming_stage(root, pub, out, next_only=False, emu_src=root, cwd=subdir)
        self.assertNotEqual(got.returncode, 0, got.stdout)
        self.assertIn("branding -> Next QEMU group (next/qemu/17124834)", got.stdout)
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
        self.commit_files(pub, {"incoming/window-extra/0001.patch": patch,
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
        self.assertEqual(release.incoming_group_hint(pub, pub / "incoming/window-extra", {"version": "0.53.0"}),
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
        copy.write_bytes((pub / "incoming/engine/0001-engine.patch").read_bytes())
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
                                         "incoming/fix-a/0001-fix.patch": outside,
                                         "incoming/fix-a/tests/probe.py": b"line one\nline two\n"})
        clone = root / "clone"
        release.run("git", "-c", "core.autocrlf=true", "clone", "-q", "-c", "core.autocrlf=true", root / "pub", clone,
                    env=release.STATUS_ENV)
        probe = clone / "incoming/fix-a/tests/probe.py"
        self.assertIn(b"\r\n", probe.read_bytes())
        # make git compare the content instead of trusting the index, as it does for a fresh clone
        later = probe.stat().st_mtime + 60
        os.utime(probe, (later, later))
        release.incoming(SimpleNamespace(output=str(out), repository=str(clone), keep_incoming=[]))
        self.assertFalse((clone / "incoming/fix-a").exists())
        self.assertEqual(sorted(release.git(clone, "diff", "--cached", "--name-only").splitlines()),
                         ["incoming/fix-a/0001-fix.patch", "incoming/fix-a/tests/probe.py"])
        # a real local change still stops the removal
        self.commit_files(root / "pub2", {".gitattributes": b"*.patch -text\n", "README.md": b"# ModAVD\n", "patches/BASE.md": b"x\n",
                                          "incoming/fix-a/0001-fix.patch": outside,
                                          "incoming/fix-a/tests/probe.py": b"line one\n"})
        changed_clone = root / "clone2"
        release.run("git", "-c", "core.autocrlf=true", "clone", "-q", "-c", "core.autocrlf=true", root / "pub2", changed_clone,
                    env=release.STATUS_ENV)
        (changed_clone / "incoming/fix-a/tests/probe.py").write_bytes(b"edited by hand\r\n")
        with self.assertRaisesRegex(RuntimeError, "local modifications"):
            release.incoming(SimpleNamespace(output=str(out), repository=str(changed_clone), keep_incoming=[]))
        self.assertTrue((changed_clone / "incoming/fix-a/tests/probe.py").exists())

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
            fields = release.text_fields(version, build, "37.2.10", log, release.SAMPLE_OWN)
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
        # measured with the longest component line there can be, before the components are known
        fields = release.text_fields("0.39.0", 39, "37.2.10", changelog, release.SAMPLE_OWN)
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
        self.assertIn("\n## What's new\n\nModAVD 0.39.0, built on Google AOSP Android Emulator 37.2.10. Components: "
                      "emulator 0.39.0 (updated in this release), manager 0.999.999 (updated in this release), ", below)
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
        own = {"manager": {"version": "0.40.2", "tagged": False}, "extras": {"version": "0.40.0", "tagged": True},
               "ime": {"version": "1.0.0"}}
        fields = release.text_fields("0.40.2", 40, "37.2.10", changelog, own)
        self.assertEqual(fields["VERSION"], "0.40.2")
        text = release.render_notes({**fields, **release.SAMPLE_ASSETS})
        upper = text.split("<!-- modavd:github-only -->")[0].split("\n", 1)[1]
        # the announcement names the version and what the package carries; only what is new in this version is marked
        self.assertEqual(text.split("\n")[1], "ModAVD 0.40.2，基于 Google AOSP Android Emulator 37.2.10 构建。"
                         "组件：模拟器 0.40.0、管理器 0.40.2（本版更新）、截图库 0.40.0、宿主输入法 1.0.0。"
                         "安装、升级和反馈见[文档站](https://modavd.github.io/)。")
        self.assertNotIn("mas", upper)
        # that line and 更新内容 are the whole announcement: nothing else is written for a release
        self.assertEqual(re.findall(r"(?m)^## .*$", upper), ["## 更新内容"])
        for gone in ["## 怎么更新", "## AUTO-MAS 版本", "## 已知问题", "发布前回归"]:
            self.assertNotIn(gone, text)
        self.assertEqual(checks.check_announcement(text, "v0.40.2", 40)["build"], 40)
        # a rebuilt emulator is new in 0.<N>.0; a component taken before its tag is new whatever its number
        self.assertEqual(release.render_components("0.41.0", 41, {"manager": {"version": "0.12.0", "tagged": False}, "ime": None}),
                         "组件：模拟器 0.41.0（本版更新）、管理器 0.12.0（本版更新）。")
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
                            release.MANAGER_VERSION_FILE: 'package buildinfo\n\nvar Version = "0.41.1"\n'},
                      "直接提交的改动")
        items, since = release.new_fragments(mgr, "HEAD", "ModAVD/ModAVDManager")
        self.assertEqual(since, "v0.41.0")
        # by file name; the pull request that added the file, unless the line names an issue itself or there is none;
        # the English line takes the Chinese line's reference unless it names its own
        self.assertEqual(items, [("修复", "调高分辨率后开机不再卡死退出 (ModAVD/ModAVDManager#168)",
                                  "Starting no longer hangs after raising the resolution (ModAVD/ModAVDManager#168)"),
                                 ("变更", "没起名的实例显示 emu-N", "An instance without a name shows as emu-N (#5)"),
                                 ("新增", "双击托盘图标隐藏或显示管理器窗口 (#188)", "Double-click the tray icon to hide or show the manager (#188)")])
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

        # the command: the ModAVD checkout at HEAD, the components at the head of upstream's release branch
        pub = root / "pub"
        commit(pub, {"changelog.d/README.md": "怎么写"}, "上一版", tag="v0.41.0")
        commit(pub, {"changelog.d/185-maximize.feat.md": "带窗口的实例：标题栏加回最大化 / 还原按钮 (#185)\n"
                                                         "Windowed instances: the title bar has the maximize / restore button again"},
               "发版：补丁 (#211)")
        git(mgr, "update-ref", "refs/remotes/upstream/release/0.41", head)
        log = root / "changelog.json"
        old = {"version": "v0.41.0", "build": 41, "min_automas": "5.7.0", "changes": {"修复": ["旧版"]}}
        release.save(log, [old])
        def collect(version, **more):
            printed = io.StringIO()
            with contextlib.redirect_stdout(printed):
                release.collect_command(SimpleNamespace(**{"build": "mas41", "patch": 0, "version": version, "changelog": str(log),
                                                           "repository": str(pub), "manager_repo": str(mgr), "extras_repo": str(fresh),
                                                           "ime_repo": None, "release_branch": "release/0.41", "note": [],
                                                           "note_en": [], "min_automas": None, **more}))
            return printed.getvalue()
        said = collect("0.41.1")
        changes = {"新增": ["带窗口的实例：标题栏加回最大化 / 还原按钮 (#185)", "双击托盘图标隐藏或显示管理器窗口 (#188)"],
                   "变更": ["没起名的实例显示 emu-N"], "修复": ["调高分辨率后开机不再卡死退出 (ModAVD/ModAVDManager#168)"]}
        changes_en = {"New": ["Windowed instances: the title bar has the maximize / restore button again (#185)",
                              "Double-click the tray icon to hide or show the manager (#188)"],
                      "Changed": ["An instance without a name shows as emu-N (#5)"],
                      "Fixed": ["Starting no longer hangs after raising the resolution (ModAVD/ModAVDManager#168)"]}
        self.assertEqual(release.load(log), [{"version": "v0.41.1", "build": 41, "min_automas": "5.7.0", "changes": changes,
                                              "changes_en": changes_en}, old])
        self.assertEqual(list(release.load(log)[0]["changes"]), ["新增", "变更", "修复"])
        self.assertEqual(list(release.load(log)[0]["changes_en"]), ["New", "Changed", "Fixed"])
        self.assertIn("ModAVDManager since v0.41.0: 3 new changelog.d files, 2 commits without one\n    补上英文 (#172)", said)
        self.assertIn("ModAVDExtras: no upstream/release/0.41", said)
        self.assertIn("- 没起名的实例显示 emu-N", said)
        self.assertIn("### Changed\n\n- An instance without a name shows as emu-N (#5)", said)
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
        collect("0.41.1", min_automas="none", manager_repo=None)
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
                release.collect_command(SimpleNamespace(**{"build": "mas41", "patch": 0, "version": version, "changelog": str(log),
                                                           "repository": str(pub), "manager_repo": None, "extras_repo": None,
                                                           "ime_repo": None, "release_branch": "release/0.41", "note": [],
                                                           "note_en": [], "min_automas": None, "hold": [], **more}))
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
                                release.MANAGER_VERSION_FILE: b'package buildinfo\n\nvar Version = "0.54.0"\n'},
                          "v0.54.0", "按键映射 (#520)")
        self.commit_files(mgr, {"changelog.d/535-probe.fix.md": "联网检测修好了\nProbe fixed".encode(),
                                release.MANAGER_VERSION_FILE: b'package buildinfo\n\nvar Version = "0.54.1"\n'},
                          message="联网检测 (#535)")
        release.git(mgr, "update-ref", "refs/remotes/upstream/release/0.54", "HEAD")
        release.save(log, [{"version": "v0.54.0", "build": "0.53.0", "min_automas": "5.9.0", "changes": {"修复": ["旧版"]}}])
        release.save(held, {"v0.54.0": {"ModAVD": ["auto.fix.md", "keep.feat.md"], "ModAVDManager": [keymap],
                                        release.AUTO_HELD: ["auto.fix.md"]}})

        def collect(**more):
            printed = io.StringIO()
            with contextlib.redirect_stdout(printed):
                release.collect_command(SimpleNamespace(**{"build": "0.53", "version": "0.54.1", "changelog": str(log),
                                                           "repository": str(pub), "manager_repo": str(mgr),
                                                           "release_branch": "release/0.54", "note": [], "note_en": [],
                                                           "min_automas": None, "hold": [], **more}))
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
        drag, socket = "windows-keymap-sequence-drag", "windows-socket-inheritance"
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
        for other in ["incoming/windows-keymap-sequence-drag-extra/x.patch", "package/modavd-bridge.ps1",
                      "package/LICENSE", "bridge/src/x.c", "prefetch/src/prefetch.c", "bridge/README.md",
                      "tools/pubrel/config/own-sources-NOTICE.txt", "docs-extra/guide.md"]:
            self.assertEqual(release.kept_topics([patch, other], keep), [], other)
        with mock.patch.object(release, "PACKAGE_TOOLS", [tests[1].removeprefix("package/")]):
            self.assertEqual(release.kept_topics(tests, keep), [])

    def test_keep_incoming_renamed_fragment(self):
        pub = self.folder() / "pub"
        self.commit_files(pub, {"changelog.d/README.md": b"notes"}, "v0.51.1")
        self.commit_files(pub, {"incoming/drag/0001.patch": b"drag", "changelog.d/drag.fix.md": "拖动\nDrag".encode()},
                          message="拖动 (#549)")
        self.commit_files(pub, {"changelog.d/drag.fix.md": "拖动\nDrag a tap".encode()}, message="改措辞")
        renamed = "keymap.fix.md"
        (pub / "changelog.d/drag.fix.md").rename(pub / "changelog.d" / renamed)
        self.commit_files(pub, {}, message="只改文件名 (#550)")
        held = set()
        self.assertEqual(release.new_fragments(pub, "HEAD", "", "0.52.0", keep_incoming=["drag"], auto_held=held),
                         ([], "v0.51.1"))
        self.assertEqual(held, {renamed})
        # Shipping the topic later should credit the original PR, not the rename.
        self.assertEqual(release.new_fragments(pub, "HEAD", "", "0.52.0"),
                         ([("修复", "拖动 (#549)", "Drag a tap (#549)")], "v0.51.1"))

    def test_keep_incoming_changelog(self):
        root = self.folder()
        pub, log = root / "pub", root / "changelog.json"
        held = log.with_name(release.HELD_FILE)
        release.save(log, [{"version": "v0.51.1", "build": "0.51.0", "min_automas": "5.9.0-beta.1",
                            "changes": {"修复": ["旧版"]}}])
        topic = "windows-keymap-sequence-drag"
        fragment = "483-sequence-drag.fix.md"
        self.commit_files(pub, {"changelog.d/README.md": b"readme"}, "v0.51.1")
        self.commit_files(pub, {f"incoming/{topic}/0001-drag.patch": b"drag",
                                f"changelog.d/{fragment}": "拖动 (#483)\nDrag".encode()}, message="拖动 (#549)")
        self.commit_files(pub, {f"changelog.d/{fragment}": "拖动 (#483)\nDrag a tap".encode()})
        self.commit_files(pub, {"incoming/windows-socket-inheritance/0003-retry.patch": b"retry",
                                "package/tests/test-bridge-sync.ps1": b"test"}, message="重试 (#563)")
        self.commit_files(pub, {f"incoming/{topic}/0002-mixed.patch": b"mixed", "package/modavd-bridge.ps1": b"ship",
                                "changelog.d/mixed.fix.md": "混合\nMixed".encode()}, message="混合 (#564)")
        self.commit_files(pub, {"changelog.d/manual.fix.md": "另一个\nAnother".encode()})

        def collect(version="0.52.0", keep=(), hold=()):
            printed = io.StringIO()
            with contextlib.redirect_stdout(printed):
                release.collect_command(SimpleNamespace(build="0.51", version=version, changelog=str(log),
                                                        repository=str(pub), note=[], min_automas=None,
                                                        keep_incoming=keep, hold=hold))
            return printed.getvalue()

        collect()
        self.assertFalse(held.exists())
        self.assertEqual(len(release.load(log)[0]["changes"]["修复"]), 3)
        keep = [topic, "windows-socket-inheritance"]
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
            release.collect_command(args)
            announced = release.load(log)[0]
            self.assertIn("Next bridge feature", str(announced["changes_en"]))
            args.no_next_bridge, args.hold = True, []
            with self.assertRaisesRegex(ValueError, "rerun collect-changelog.ps1 -NoNextBridge"):
                release.require_next_bridge_hold(args, announced)
            release.collect_command(args)
            current = release.load(log)[0]
            self.assertNotIn("桥功能", str(current))
            self.assertNotIn("Next bridge feature", str(current))
            self.assertEqual(release.load(held)["v0.51.1"], {"ModAVD": [fragment, "manual.fix.md"],
                                                             release.AUTO_HELD: [fragment]})
            frozen = log.read_bytes(), held.read_bytes()
            release.require_next_bridge_hold(args, current)
            with self.assertRaisesRegex(ValueError, "not held"):
                release.require_next_bridge_hold(args, announced)  # stale notes, despite a recorded hold
            release.collect_command(args)
            self.assertEqual((log.read_bytes(), held.read_bytes()), frozen)
            args.no_next_bridge = False
            release.collect_command(args)
            self.assertIn("Next bridge feature", str(release.load(log)[0]["changes_en"]))
            self.assertEqual(release.load(held)["v0.51.1"], {"ModAVD": ["manual.fix.md"]})
            # Explicit manual hold on the same fragment does not get turned into an automatic hold.
            args.no_next_bridge, args.hold = True, [f"ModAVD:{fragment}"]
            release.collect_command(args)
            args.no_next_bridge, args.hold = False, []
            release.collect_command(args)
            self.assertEqual(release.load(held)["v0.51.1"], {"ModAVD": [fragment]})
            # Clearing manual holds never forces an expressly omitted binary into the notes.
            args.no_next_bridge, args.hold = True, ["none"]
            release.collect_command(args)
            self.assertEqual(release.load(held)["v0.51.1"], {"ModAVD": [fragment], release.AUTO_HELD: [fragment]})
            release.git(repo, "tag", "v0.51.1")
            args.version, args.no_next_bridge, args.hold = "0.51.2", False, []
            release.collect_command(args)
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
        manager_version = lambda v: {release.MANAGER_VERSION_FILE: f'package buildinfo\n\nvar Version = "{v}"\n'}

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

        # ModAVDExtras at its own 0.3.1 on release/0.44: not rebuilt, so nothing of it is announced
        extras = root / "extras"
        cmake = lambda v: {release.EXTRAS_VERSION_FILE: f"project(ModAVDExtras VERSION {v} LANGUAGES C)\n"}
        commit(extras, {"changelog.d/README.md": "怎么写", **cmake("0.3.1")}, "0.3.1", tag="v0.3.1")
        commit(extras, {"changelog.d/c.fix.md": "截图库修的\nFixed in the capture library"}, "截图库 (#12)")
        git(extras, "update-ref", "refs/remotes/upstream/release/0.44", "HEAD")
        # The IME moved from standalone v1.0.0 to aligned releases. Its branch head is already tagged.
        ime = root / "ime"
        commit(ime, {"changelog.d/README.md": "怎么写", "changelog.d/d.feat.md": "输入法加的\nAdded in the IME",
                     release.IME_MANIFEST: '<manifest android:versionName="1.0" android:versionCode="1"/>'}, "1.0.0 (#1)",
               tag="v1.0.0")
        commit(ime, {"changelog.d/e.fix.md": "输入法修的\nFixed in the IME",
                     release.IME_MANIFEST: '<manifest android:versionName="0.44.0"/>'}, "输入法 (#13)", tag="v0.44.0")
        git(ime, "update-ref", "refs/remotes/upstream/release/0.44", "HEAD")

        log = root / "changelog.json"
        released = {"version": "v0.43.0", "build": "0.43.0", "min_automas": "5.9.0-beta.1",
                    "changes": {"新增": ["0.43 加的"]}, "changes_en": {"New": ["Added in 0.43"]}}
        release.save(log, [released])
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            release.collect_command(SimpleNamespace(build="0.44", patch=0, version="0.44.0", changelog=str(log),
                                                    repository=str(emu), manager_repo=str(mgr), extras_repo=str(extras),
                                                    ime_repo=str(ime), release_branch="release/0.44", note=[], note_en=[],
                                                    min_automas=None))
        said = printed.getvalue()
        entry = release.load(log)[0]
        self.assertEqual((entry["version"], entry["changes"]),
                         ("v0.44.0", {"新增": ["0.44 加的 (#11)"],
                                      "修复": ["0.44 修的 (ModAVD/ModAVDManager#5)", "输入法修的 (ModAVD/ModAVDHostIME#13)"]}))
        self.assertEqual(release.load(log)[1:], [released])
        for part in ["ModAVD since v0.43.0: 1 new", "ModAVDManager since v0.43.0: 1 new", "ModAVDHostIME since v1.0.0: 1 new",
                     "ModAVDExtras: upstream/release/0.44 is at 0.3.1, not 0.44.0, taken as not rebuilt"]:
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

    def test_collect_reused_and_rebuilt_ime(self):
        root = self.folder()
        repo, ime, log = root / "repo", root / "ime", root / "changelog.json"
        self.commit_files(repo, {"changelog.d/main.fix.md": "主包修复\nPackage fix".encode()})
        self.commit_files(ime, {release.IME_MANIFEST: b'<manifest android:versionName="0.51.0"/>',
                                "changelog.d/576-next-ime.feat.md": "旧输入法条目\nOld IME item".encode()}, "v0.51.0")
        release.save(log, [])
        args = SimpleNamespace(build="0.51", version="0.51.1", changelog=str(log), repository=repo, ime_repo=ime,
                               release_branch="release/0.51", note=[], note_en=[], min_automas="5.9.0-beta.1")

        def collect():
            release.git(ime, "update-ref", "refs/remotes/upstream/release/0.51", "HEAD")
            with contextlib.redirect_stdout(io.StringIO()):
                release.collect_command(args)
            return release.load(log)[0]["changes"]

        self.assertEqual(collect(), {"修复": ["主包修复"]})
        self.commit_files(ime, {release.IME_MANIFEST: b'<manifest android:versionName="0.51.1"/>',
                                "changelog.d/new.feat.md": "新输入法条目\nNew IME item".encode()})
        expected = {"修复": ["主包修复"], "新增": ["新输入法条目"]}
        self.assertEqual(collect(), expected)
        release.git(ime, "tag", "v0.51.1")
        self.assertEqual(collect(), expected)

    def test_component_takes_the_release_version(self):
        """A component rebuilt for a release takes the release's version, and its release page only points at the
        ModAVD release of that version."""
        tagged = {"version": "0.42.0", "tagged": True}
        release.check_component_versions({"manager": {"version": "0.42.3", "tagged": False}, "extras": tagged,
                                          "ime": {"version": "1.0.0"}, "nothing": None}, "0.42.3")
        with self.assertRaisesRegex(ValueError, r"not at this release's version 0\.42\.3: manager 0\.13\.0, extras 0\.42\.2"):
            release.check_component_versions({"manager": {"version": "0.13.0", "tagged": False},
                                              "extras": {"version": "0.42.2", "tagged": False}, "ime": tagged}, "0.42.3")
        sums = f"{'b' * 64}  tools/modavd.exe\n{'a' * 64}  ModAVD.exe\n"
        text = release.component_notes("manager", "0.42.3", sums)
        self.assertTrue(text.startswith("# ModAVDManager v0.42.3\n\nModAVDManager（管理器和命令行）0.42.3，随 "
                                        "[ModAVD 0.42.3](https://github.com/ModAVD/ModAVD/releases/tag/v0.42.3) 发布。"))
        self.assertIn("ships with [ModAVD 0.42.3](https://github.com/ModAVD/ModAVD/releases/tag/v0.42.3)", text)
        self.assertTrue(text.endswith(f"| `ModAVD.exe` | `{'a' * 64}` |\n| `tools/modavd.exe` | `{'b' * 64}` |\n"))
        path = self.folder()
        (path / "sums.txt").write_text(sums, encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            release.component_notes_command(SimpleNamespace(component="extras", version="0.42.3", sums=str(path / "sums.txt"),
                                                            notes_output=str(path / "0.42.3.md")))
        self.assertIn("# ModAVDExtras v0.42.3\n", (path / "0.42.3.md").read_text(encoding="utf-8"))
        for bad in [dict(component="other"), dict(version=None), dict(sums=None)]:
            with self.assertRaises(ValueError):
                release.component_notes_command(SimpleNamespace(**{"component": "ime", "version": "0.42.3", "sums": str(path / "sums.txt"),
                                                                   "notes_output": str(path / "x.md"), **bad}))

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
        cmd = [sys.executable, "-I", str(HERE / "release_tools.py"), "next-version", "--build", "0.51",
               "--repository", str(repo), "--changelog", str(log)]
        reason = "新引擎改用 Google Play 正式版系统镜像"
        for extra, expected in [([], "0.51.2"), (["--minor-reason", "  "], "0.51.2"),
                                (["--minor-reason", reason], "0.52.0")]:
            self.assertEqual(subprocess.check_output(cmd + extra, text=True).strip(), expected)

        entries = [{"version": "v0.52.0", "build": "0.51.0"}, prev]
        for value in ("", "  ", reason):
            _, stop = release.component_table({}, "0.52.0", "0.51.0", entries, minor_reason=value)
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
        _, stop = release.component_table({}, "1.0.0", "0.53.0", entries, major_reason="explicit")
        self.assertFalse(stop, stop)
        _, stop = release.component_table({}, "1.0.0", "0.53.0", entries)
        self.assertTrue(stop, stop)

    def test_component_tag_ignores_standalone_ime(self):
        repo = self.folder() / "ime"
        self.commit_files(repo, {release.IME_MANIFEST: b'<manifest android:versionCode="1" android:versionName="1.0"/>'}, "v1.0.0")
        for version in ("0.9.9", "0.51.0", "1.1.0", "1.10.0"):
            self.commit_files(repo, {release.IME_MANIFEST: f'<manifest android:versionName="{version}"/>'.encode()}, "v" + version)
        self.assertEqual(release.release_tags(repo, component="ime")["v1.0.0"][0], (-1, 0, 0))
        self.assertEqual(release.component_tag_at_release(repo, "1.0.0", "ime"), "v0.51.0")
        self.assertEqual(release.component_tag_at_release(repo, "0.54.3", "ime"), "v0.51.0")
        self.assertEqual(release.component_tag_at_release(repo, "1.9.0", "ime"), "v1.1.0")
        self.assertEqual(release.component_tag_at_release(repo, "1.10.0", "ime"), "v1.10.0")
        self.assertEqual(release.component_tag_at_release(repo, "1.0.0", "manager"), "v1.0.0")
        args = [sys.executable, "-I", str(HERE / "release_tools.py"), "component-tag", "--repository", str(repo),
                "--version", "1.0.0", "--component", "ime"]
        self.assertEqual(subprocess.check_output(args, text=True).strip(), "v0.51.0")
        self.commit_files(repo, {release.IME_MANIFEST: b'<manifest android:versionCode="10000" android:versionName="1.0.0"/>'})
        release.git(repo, "tag", "-f", "v1.0.0")
        self.assertEqual(release.component_tag_at_release(repo, "1.0.0", "ime"), "v1.0.0")

    def test_ime_version_code(self):
        expected = {"0.53.0": 5300, "0.54.0": 5400, "0.54.1": 5401, "0.99.99": 9999,
                    "1.0.0": 10000, "1.2.3": 10203, "214748.36.47": 2147483647}
        for version, code in expected.items():
            with self.subTest(version=version):
                self.assertEqual(release.ime_version_code(version), code)
        for version in ("0.44.100", "0.100.0", "1.100.0", "1.0.100", "1.0", "1.02.3", "1.0.0-rc", "214748.36.48"):
            with self.subTest(version=version), self.assertRaises(ValueError):
                release.ime_version_code(version)

    def test_version_files(self):
        self.assertEqual(release.bump_version_text("manager", 'x\nvar Version = "0.44.0"\n', "0.45.0"), 'x\nvar Version = "0.45.0"\n')
        self.assertEqual(release.bump_version_text("extras", "project(ModAVDExtras VERSION 0.3.1 LANGUAGES C)\n", "0.45.0"),
                         "project(ModAVDExtras VERSION 0.45.0 LANGUAGES C)\n")
        self.assertEqual(release.bump_version_text("ime", '<m android:versionCode="1"\n android:versionName="1.0">', "0.45.1"),
                         '<m android:versionCode="4501"\n android:versionName="0.45.1">')
        self.assertEqual(release.bump_version_text("ime", '<m android:versionCode="9999" android:versionName="0.99.99">', "1.0.0"),
                         '<m android:versionCode="10000" android:versionName="1.0.0">')
        with self.assertRaisesRegex(ValueError, "exactly one"):
            release.bump_version_text("manager", 'var Version = "1"\nvar Version = "2"\n', "0.45.0")
        with self.assertRaises(ValueError):
            release.bump_version_text("kernelsu", "", "0.45.0")
        text = release.bump_kernelsu_pin(profile_go("v3.3.1-a14-6.1", 100, KSU_OLD).decode(), "v0.45.0", KSU_FILE, 200, KSU_NEW)
        self.assertEqual(text, profile_go("v0.45.0", 200, KSU_NEW).decode())
        with self.assertRaises(ValueError):
            release.bump_kernelsu_pin(text, "v3.3.1-a14-6.1", KSU_FILE, 200, KSU_NEW)

    def test_chain_plan(self):
        root = self.folder()
        r = self.repos(root)
        # nothing new anywhere: every component keeps its release
        plan = {i["key"]: i for i in release.chain_plan(r, "0.44.1", "release/0.44")}
        self.assertEqual({k: i["action"] for k, i in plan.items()}, dict.fromkeys(plan, "reuse"))
        self.assertEqual(plan["kernelsu"]["since"], "v3.3.1-a14-6.1")
        self.assertEqual(plan["ime"]["since"], "v1.0.0")
        # The host IME moved from its standalone v1.0.0 numbering to the package's v0.N.P numbering.
        self.commit_files(Path(r["ime"]), {"ime/AndroidManifest.xml": b'<manifest android:versionName="0.44.0"/>\n'}, "v0.44.0")
        self.main_here(r["ime"])
        plan = {i["key"]: i for i in release.chain_plan(r, "0.44.1", "release/0.44")}
        self.assertEqual((plan["ime"]["since"], plan["ime"]["action"], plan["ime"]["commits"]), ("v0.44.0", "reuse", []))
        # a new commit on the IME's main: it moves, onto a release branch still to be made
        self.commit_files(Path(r["ime"]), {"README.md": b"docs\n"})
        self.main_here(r["ime"])
        # a KernelSU commit without a pin yet (not verified on a device): kept, and said so
        self.commit_files(Path(r["kernelsu"]), {"targets.json": targets_json(None, None)})
        self.main_here(r["kernelsu"])
        plan = {i["key"]: i for i in release.chain_plan(r, "0.44.1", "release/0.44")}
        self.assertEqual((plan["ime"]["action"], plan["ime"]["branch"], plan["ime"]["commits"]), ("bump", "missing", ["x"]))
        self.assertEqual(plan["ime"]["ime_version_code"], 4401)
        plan_1x = {i["key"]: i for i in release.chain_plan(r, "1.2.3", "release/1.2")}
        self.assertEqual((plan_1x["ime"]["action"], plan_1x["ime"]["ime_version_code"]), ("bump", 10203))
        with self.assertRaisesRegex(ValueError, "minor and patch below 100"):
            release.chain_plan(r, "1.2.100", "release/1.2")
        self.assertEqual(release.new_fragments(r["ime"], "HEAD", "ModAVD/ModAVDHostIME"), ([], "v0.44.0"))
        self.assertEqual((plan["kernelsu"]["action"], plan["manager"]["action"]), ("reuse", "reuse"))
        self.assertIn("还没上机验证", plan["kernelsu"]["why"])
        # pinned now: KernelSU moves to v0.44.1, and the manager with it (its pin changes)
        self.commit_files(Path(r["kernelsu"]), {"targets.json": targets_json(200, KSU_NEW)})
        self.main_here(r["kernelsu"])
        plan = {i["key"]: i for i in release.chain_plan(r, "0.44.1", "release/0.44")}
        pin = ("v0.44.1", KSU_FILE, 200, KSU_NEW)
        self.assertEqual((plan["kernelsu"]["action"], plan["kernelsu"]["kernelsu"]), ("bump", pin))
        self.assertEqual((plan["manager"]["action"], plan["manager"]["kernelsu"], plan["manager"]["branch"]), ("bump", pin, "missing"))
        self.assertEqual(plan["extras"]["action"], "reuse")
        # release branches: at main, behind main (fast-forward), already prepared, diverged
        mgr = Path(r["manager"])
        release.git(mgr, "update-ref", "refs/remotes/upstream/release/0.44", "HEAD")
        self.assertEqual(release.chain_plan(r, "0.44.1", "release/0.44")[0]["branch"], "at-main")
        self.commit_files(mgr, {"main.go": b"package main\n"})
        self.main_here(mgr)
        self.assertEqual(release.chain_plan(r, "0.44.1", "release/0.44")[0]["branch"], "behind")
        release.git(mgr, "checkout", "-q", "-b", "prep", "refs/remotes/upstream/release/0.44")
        self.commit_files(mgr, {"internal/buildinfo/buildinfo.go": b'package buildinfo\n\nvar Version = "0.44.1"\n'})
        release.git(mgr, "update-ref", "refs/remotes/upstream/release/0.44", "HEAD")
        self.assertEqual(release.chain_plan(r, "0.44.1", "release/0.44")[0]["action"], "prepared")
        self.commit_files(mgr, {"internal/buildinfo/buildinfo.go": b'package buildinfo\n\nvar Version = "0.44.9"\n'})
        release.git(mgr, "update-ref", "refs/remotes/upstream/release/0.44", "HEAD")
        first = release.chain_plan(r, "0.44.1", "release/0.44")[0]
        self.assertEqual((first["action"], first["branch"]), ("stop", "diverged"))

    def test_freeze_kernelsu_targets_independently(self):
        root = self.folder()
        r = self.repos(root)
        mgr, ksu = Path(r["manager"]), Path(r["kernelsu"])
        # The three-file layout shipped in Manager v0.52.0 also has a Next module to freeze.
        self.commit_files(mgr, {release.KERNELSU_PROFILE_FILE: next_profile_go(manager=False).encode()})
        self.main_here(mgr)
        self.commit_files(ksu, {"targets.json": next_targets_json(False, True)})
        self.main_here(ksu)
        legacy = release.chain_plan(r, "0.44.1", "release/0.44")
        self.assertEqual(legacy[0]["kernelsu_next"][:2], ("v0.44.1", NEXT_KSU_FILE))
        text = next_profile_go()
        self.commit_files(mgr, {release.KERNELSU_PROFILE_FILE: text.encode()})
        self.main_here(mgr)
        for classic, pinned in [(False, False), (True, False), (True, True), (False, True)]:
            with self.subTest(classic=classic, pinned=pinned):
                self.commit_files(ksu, {"targets.json": next_targets_json(classic, pinned)})
                self.main_here(ksu)
                plan = release.chain_plan(r, "0.44.1", "release/0.44")
                self.assertEqual(plan[-1]["action"], "bump" if classic or pinned else "reuse")
                self.assertEqual(bool(plan[0]["kernelsu"]), classic)
                self.assertEqual(bool(plan[0].get("kernelsu_next")), pinned)
        pin = plan[0]["kernelsu_next"]
        self.assertEqual(pin[:2], ("v0.44.1", NEXT_KSU_FILE))
        path = root / "profile.go"
        path.write_bytes(text.replace("\n", "\r\n").encode())
        release.chain_edit_command(SimpleNamespace(sums=path, component="kernelsu-next-pin",
                                                   kernelsu_pin=",".join(map(str, pin)), version=None))
        edited = path.read_bytes().decode()
        profile, _ = release.parse_next_ksu(edited)
        self.assertEqual(release.next_ksu_pin(profile), pin)
        self.assertIn("ModAVDKernelSU/releases/download/v0.44.1/" + NEXT_KSU_FILE, edited)
        self.assertEqual(edited, release.bump_next_ksu_pin(edited, *pin))
        original = text.replace("\n", "\r\n")
        before, old_module = release.parse_next_ksu(original)
        _, new_module = release.parse_next_ksu(edited)
        self.assertEqual(edited, original[:old_module.start()] + new_module.group() + original[old_module.end():])
        self.assertEqual(profile["files"]["manager.apk"], before["files"]["manager.apk"])
        self.assertEqual(release.checked_ksu_release({"tag": "v0.44.1"}, ksu, pin)["tagged"], False)
        with self.assertRaisesRegex(ValueError, "targets.json"):
            release.checked_ksu_release({"tag": "v0.44.1"}, ksu, (*pin[:3], KSU_OLD))
        for field in ("version", "kmi"):
            bad = {**profile, field: "wrong"}
            file = f"a17-api37-6.12_kernelsu-v{bad['version']}_kernelsu.ko"
            with self.assertRaisesRegex(ValueError, "version or KMI"):
                release.kernelsu_target_pin(ksu, "HEAD", file, bad)
        # A next-only release becomes the baseline, even if the classic target still uses the hand-made tag.
        release.git(ksu, "tag", "v0.44.1")
        self.commit_files(mgr, {release.KERNELSU_PROFILE_FILE: edited.encode()})
        self.main_here(mgr)
        item = release.chain_plan(r, "0.44.2", "release/0.44")[-1]
        self.assertEqual((item["since"], item["action"]), ("v0.44.1", "reuse"))
        release.git(mgr, "update-ref", "refs/remotes/upstream/release/0.44", "HEAD")
        args = SimpleNamespace(manager_repo=mgr, kernelsu_repo=ksu, release_branch="release/0.44")
        sources = release.collect_sources(args, "0.44.1")
        self.assertIn("ModAVDKernelSU", [row[0] for row in sources])
        own = {"kernelsu": release.kernelsu_release({"repo": mgr, "commit": "HEAD"}, ksu),
               "kernelsu_next": profile, "kernelsu_next_module": release.checked_ksu_release({}, ksu, pin, profile)}
        lines, stop = release.component_table(own, "0.44.1", "0.44.0", [{"version": "v0.44.1", "build": "0.44.0"}])
        self.assertFalse(stop)
        self.assertIn("KernelSU 模块：v0.44.1", "\n".join(lines))

    def test_kernelsu_recorded_from_the_manager_pin(self):
        root = self.folder()
        r = self.repos(root)
        mgr = {"repo": r["manager"], "commit": release.git(r["manager"], "rev-parse", "HEAD"), "tag": "v0.44.0"}
        got = release.kernelsu_release(mgr, r["kernelsu"])
        self.assertEqual((got["tag"], got["tagged"], got["file"], got["size"]), ("v3.3.1-a14-6.1", True, KSU_FILE, 100))
        with self.assertRaisesRegex(ValueError, "KernelsuRepo"):
            release.kernelsu_release(mgr, None)
        # a manager without KernelSU
        self.commit_files(root / "old", {"go.mod": b"module x\n"})
        self.assertIsNone(release.kernelsu_release({"repo": str(root / "old"), "commit": "HEAD", "tag": "v0.1.0"}, None))
        # the manager pins v0.45.0, not tagged yet: taken at upstream/main, whose targets.json must pin the same
        self.commit_files(Path(r["manager"]), {"internal/kernelsu/profile.go": profile_go("v0.45.0", 200, KSU_NEW)})
        mgr["commit"] = release.git(r["manager"], "rev-parse", "HEAD")
        with self.assertRaisesRegex(ValueError, "does not pin"):
            release.kernelsu_release(mgr, r["kernelsu"])
        self.commit_files(Path(r["kernelsu"]), {"targets.json": targets_json(200, KSU_NEW)})
        self.main_here(r["kernelsu"])
        got = release.kernelsu_release(mgr, r["kernelsu"])
        self.assertEqual((got["version"], got["tagged"], got["commit"]), ("0.45.0", False, release.git(r["kernelsu"], "rev-parse", "HEAD")))
        release.check_component_versions({"kernelsu": got}, "0.45.0")
        with self.assertRaisesRegex(ValueError, "Not tagged yet and not at this release's version"):
            release.check_component_versions({"kernelsu": got}, "0.44.1")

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

        def table(version, build, baseline="0.51.0"):
            entries = [{"version": "v" + version, "build": build}, {"version": "v0.52.0", "build": baseline}]
            aosp = release.aosp_comparisons(args, series, entries)
            lines, stop = release.component_table({}, version, build, entries, aosp=aosp)
            self.assertEqual(stop, [])
            return "\n".join(lines)

        for baseline in ("0.51.0", 41):
            text = table("0.53.0", "0.53.0", baseline)
            self.assertIn(f"本次构建 {built[:12]} 比上一版（{previous[:12]}）多 1 个提交", text)
            self.assertIn("in SDK", text)
            self.assertNotIn("previously shipped", text)
            self.assertNotIn("parked", text)
        text = table("0.52.1", "0.51.0")
        self.assertIn(f"mas/park 比上一版（{previous[:12]}）多 2 个提交", text)
        self.assertIn("parked only", text)
        self.assertIn("要不要带由你定", text)
        self.assertIn("查不了", table("0.53.0", "0.53.0", "0.50.0"))

    def test_component_table(self):
        root = self.folder()
        r = self.repos(root)
        modavd = root / "modavd"
        self.commit_files(modavd, {"a": b"1"}, "v0.44.0")
        own = {}
        for key, tag, version in (("manager", "v0.44.0", "0.44.0"), ("extras", "v0.3.1", "0.3.1"), ("ime", "v1.0.0", "1.0.0")):
            own[key] = {"repo": r[key], "version": version, "tag": tag, "tagged": True,
                        "commit": release.git(r[key], "rev-parse", f"{tag}^{{commit}}")}
        entries = [{"version": "v0.44.1", "build": "0.44.0"}, {"version": "v0.44.0", "build": "0.44.0"}]
        lines, stop = release.component_table(own, "0.44.1", "0.44.0", entries, str(modavd))
        self.assertEqual(stop, [])
        self.assertIn("KernelSU 模块：包里没有", "\n".join(lines))
        # main moved on past the shipped extras: marked, not stopped (chain-components.ps1 moves versions)
        self.commit_files(Path(r["extras"]), {"changelog.d/9-x.fix.md": "修好了\nFixed\n".encode()})
        self.main_here(r["extras"])
        lines, stop = release.component_table(own, "0.44.1", "0.44.0", entries, str(modavd))
        text = "\n".join(lines)
        self.assertEqual(stop, [])
        self.assertIn("截图库：v0.3.1", text)
        self.assertIn("main 有新提交，这一版却沿用旧版本", text)
        self.assertIn("changelog.d/9-x.fix.md", text)
        # the rules: middle number, a ModAVD tag that exists, an older component than the newest release, a pending tag that exists
        _, stop = release.component_table(own, "0.45.0", "0.44.0", entries, str(modavd))
        self.assertTrue(any("只动第三位" in s for s in stop), stop)
        _, stop = release.component_table(own, "0.44.0", "0.44.0", entries, str(modavd))
        self.assertTrue(any("已经有 tag v0.44.0" in s for s in stop), stop)
        release.git(r["ime"], "tag", "v1.1.0")
        _, stop = release.component_table(own, "0.44.1", "0.44.0", entries, str(modavd))
        self.assertTrue(any("比仓库最新发布的 v1.1.0 旧" in s for s in stop), stop)
        release.git(r["ime"], "tag", "-d", "v1.1.0")
        self.commit_files(Path(r["ime"]), {"ime/AndroidManifest.xml": b'<manifest android:versionName="0.44.0"/>\n'}, "v0.44.0")
        self.main_here(r["ime"])
        _, stop = release.component_table(own, "0.44.1", "0.44.0", entries, str(modavd))
        self.assertTrue(any("比仓库最新发布的 v0.44.0 旧" in s for s in stop), stop)
        own["ime"] = {**own["ime"], "version": "0.44.0", "tag": "v0.44.0", "commit": release.git(r["ime"], "rev-parse", "HEAD")}
        _, stop = release.component_table(own, "0.44.1", "0.44.0", entries, str(modavd))
        self.assertEqual(stop, [])
        pending = {**own["extras"], "version": "0.3.1", "tag": "v0.3.1", "tagged": False}
        _, stop = release.component_table({"extras": pending}, "0.44.1", "0.44.0", entries, str(modavd))
        self.assertTrue(any("要新打的 v0.3.1 已经有了" in s for s in stop), stop)
        # the emulator: commits of a parked branch beyond the previous release are listed
        src = root / "qemu"
        self.commit_files(src, {"a.c": b"1"})
        since = release.git(src, "rev-parse", "HEAD")
        self.commit_files(src, {"a.c": b"2"})
        aosp = [{"repo": "external/qemu", "path": str(src), "branch": "HEAD", "since": since}]
        lines, _ = release.component_table(own, "0.44.1", "0.44.0", entries, str(modavd), aosp)
        self.assertIn("external/qemu HEAD 比上一版", "\n".join(lines))
        self.assertIn("这一版没重编，要不要带由你定", "\n".join(lines))

    def test_launcher_status_row(self):
        """chain-components.ps1's read-only desktop row: pinned version and commit, and how far the clone's origin/main is."""
        root = self.folder()
        pin = release.launcher_pin()
        head = f"应用列表桌面：固定 {pin['version']}（{pin['commit'][:12]}）"
        self.assertEqual(release.launcher_status(None), head + "；LauncherRepo 没有克隆")
        self.assertEqual(release.launcher_status(str(root / "nothing")), head + "；LauncherRepo 没有克隆")
        src = root / "launcher"
        self.commit_files(src, {"a": b"1"})
        first = release.git(src, "rev-parse", "HEAD")
        self.commit_files(src, {"a": b"2"})
        self.commit_files(src, {"a": b"3"})
        fake = root / "launcher.json"
        release.save(fake, {"version": "1.1.0", "version_code": 2, "commit": first})
        with mock.patch.object(release, "LAUNCHER_PIN", fake):
            head = f"应用列表桌面：固定 1.1.0（{first[:12]}）"
            # cloned but never fetched: no origin/main to read
            self.assertEqual(release.launcher_status(str(src)), head + "；LauncherRepo 读不到 origin/main 或固定的提交（没 fetch？）")
            release.git(src, "update-ref", "refs/remotes/origin/main", "HEAD")
            self.assertEqual(release.launcher_status(str(src)), head + "；LauncherRepo 的 origin/main 比它多 2 个提交")
            release.git(src, "update-ref", "refs/remotes/origin/main", first)
            self.assertEqual(release.launcher_status(str(src)), head + "；LauncherRepo 的 origin/main 没有更新的提交")
            # the pinned commit is not in the clone: said so, not raised
            other = root / "other"
            self.commit_files(other, {"b": b"1"})
            release.git(other, "update-ref", "refs/remotes/origin/main", "HEAD")
            self.assertIn("读不到", release.launcher_status(str(other)))
            # the command prints the row and leaves the exit code alone
            out = io.StringIO()
            with mock.patch.object(sys, "argv", ["release_tools.py", "launcher-status", "--launcher-repo", str(src)]), contextlib.redirect_stdout(out):
                self.assertEqual(release.main(), 0)
            self.assertEqual(out.getvalue().strip(), head + "；LauncherRepo 的 origin/main 没有更新的提交")

    # ---- PowerShell parts. The functions are taken out of the real scripts by the parser and run with stand-ins for what
    # they read from the script scope; the whole-script runs need Windows (the scripts dot-source tools\local.ps1 with a backslash).
    PWSH = shutil.which("pwsh")
    WINDOWS_PWSH = os.name == "nt" and PWSH is not None

    def pwsh_script(self, text, *args):
        script = WORK / f"run_{self._testMethodName}.ps1"
        script.write_text(text, encoding="utf-8-sig")
        p = subprocess.run([self.PWSH, "-NoProfile", "-NonInteractive", "-File", str(script), *map(str, args)],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300)
        return p.returncode, p.stdout.decode("utf-8", "replace")

    @staticmethod
    def ps_functions(script, *names):
        """PowerShell source that defines those functions of release/pubrel/<script> (taken by the parser, so the real ones)."""
        path = (HERE / script).as_posix()
        return (f"$ast = [Management.Automation.Language.Parser]::ParseFile('{path}', [ref]$null, [ref]$null)\n"
                f"foreach ($f in $ast.FindAll({{ param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -in {','.join(repr(n) for n in names)} }}, $true)) "
                "{ . ([scriptblock]::Create($f.Extent.Text)) }\n")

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
        for rel, data in {"lic/LICENSES/AGPL-3.0.txt": b"agpl\n", "lic/LICENSES/NOTICE.txt": b"notice\n",
                          "base/SHA256SUMS-sources.txt": b"sums\n"}.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_bytes(data)
        text = self.ps_functions("release-chain.ps1", "Sha", "Get-TreeHash", "Get-PackageFingerprint") + f"""
$Utf8 = [Text.UTF8Encoding]::new($false); $BuildFull = '0.50.0'; $Version = '0.50.0'; $Sdk = '{sdk}'; $Wt = 'wt'
$Components = [ordered]@{{ manager = @{{ Repo = 'm' }} }}; $KernelsuRepo = 'k'; $InstallerApk = ''; $CommunityManager = ''
$PrivateRules = '{root / "rules.json"}'
$LicensePackage = '{root / "lic"}'; $Baseline = '{root / "base"}'
function Try-Git {{ '' }}
function Get-LatestTag {{ 'v0.49.0' }}
$files = @{{ Launcher = [pscustomobject]@{{ commit = 'c'; filename = 'f.apk'; sha256 = 's' }} }}
function Show([string]$n) {{ $r = Get-PackageFingerprint $files; "$n $($r.hash) [$($r.inputs['license-package'].Length)] [$($r.inputs['baseline-sources'])]" }}
Show 'first'; Show 'again'
[IO.File]::WriteAllText('{root / "lic/LICENSES/NOTICE.txt"}', 'fixed notice')
Show 'license-edited'
[IO.File]::WriteAllText('{root / "lic/LICENSES/MIT.txt"}', 'mit')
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
        all change the fingerprint; the same inputs keep it. With the new engine, the planned next/ series is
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
        series = wt / "patches/series.json"
        rules = root / "rules.json"
        rules.write_text('{"rules": {}}\n', encoding="utf-8")
        text = self.ps_functions("release-chain.ps1", "Sha", "Get-TreeHash", "Get-NextSeriesKey", "Get-PackageFingerprint") + f"""
$Utf8 = [Text.UTF8Encoding]::new($false); $BuildFull = '0.50.0'; $Version = '0.50.0'; $Sdk = '{sdk}'; $Wt = '{wt}'
$Components = [ordered]@{{ manager = @{{ Repo = 'm' }} }}; $KernelsuRepo = 'k'; $InstallerApk = ''; $CommunityManager = ''
$LicensePackage = ''; $Baseline = ''; $PrivateRules = '{rules}'; $NextEngine = ''; $NextEngineManifest = ''
function Try-Git {{ '' }}
function Get-LatestTag {{ 'v0.49.0' }}
$files = @{{ Launcher = [pscustomobject]@{{ commit = 'c'; filename = 'f.apk'; sha256 = 's' }} }}
function F($v) {{ if ("$v") {{ "$v" }} else {{ '-' }} }}
function Show([string]$n) {{ $r = Get-PackageFingerprint $files $ksuProfile; "$n $($r.hash) $($r.inputs['next-engine']) $($r.inputs['window:fishtank']) $(F $r.inputs['file:NextEngine']) $(F $r.inputs['file:fishtank.exe'])" }}
function WriteSeries([string]$count, [string]$tree, [string]$repo = 'hardware/generic/goldfish') {{
    $base = 'a' * 40
    $rows = '[{{"dir":"qemu/0.50.0","base":"' + $base + '","count":9,"tree":"' + $base + '"}},{{"dir":"next/goldfish/1","repo":"' + $repo + '","base":"' + $base + '","count":' + $count + ',"tree":"' + $tree + '"}}]'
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
$bridgePair = @('{root / "shim.so"}', '{root / "gate.so"}')
foreach ($file in $bridgePair) {{ [IO.File]::WriteAllText($file, 'first') }}
Show 'pair'
[IO.File]::WriteAllText($bridgePair[0], 'other')
Show 'shim-changed'
[IO.File]::WriteAllText($bridgePair[1], 'other')
Show 'gate-changed'
$bridgePair = @()
$KernelsuNextDir = '{root}'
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
        self.assertEqual(fp["three"], fp["three-extra"])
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
    def test_package_reuse_is_refused_when_the_patch_plan_changed(self):
        """A matching fingerprint is not the last word: carrying the new engine, the build manifest is checked
        against the current next/ series again before the old package is reused. Only an unchanged plan reuses."""
        root = self.folder()
        out = root / "out"
        out.mkdir()
        (out / ".modavd-release.json").write_text("{}", encoding="utf-8")
        (out / "ModAVD-0.50.0-win-x64.zip").write_bytes(b"old package")
        wt = root / "wt"
        (wt / "patches").mkdir(parents=True)
        series = wt / "patches/series.json"
        manifest = root / "build-next-manifest.json"
        base, tree = "a" * 40, "b" * 40
        rows = [{"dir": "qemu/0.50.0", "repo": "external/qemu", "base": base, "count": 9, "tree": base},
                {"dir": "next/goldfish/1", "repo": "hardware/generic/goldfish", "base": base, "count": 5, "tree": tree}]

        def write_plan(rows):
            series.write_text(json.dumps(rows), encoding="utf-8")

        def write_manifest(**group):
            g = {**{k: v for k, v in rows[1].items() if k != "count"}, "patches": rows[1]["count"], "replayed": True, **group}
            manifest.write_text(json.dumps({"schema": 2, "groups": [g]}), encoding="utf-8")

        write_plan(rows)
        write_manifest()
        text = self.ps_functions("release-chain.ps1", "Test-PackageReuse") + f"""
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$Output = '{out}'; $Version = '0.50.0'; $Wt = '{wt}'; $NextEngine = '{root / "engine.zip"}'; $NextEngineManifest = '{manifest}'
$Python = '{sys.executable}'; $Tool = '{HERE / "release_tools.py"}'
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
        text_engine = text.replace("$NextEngine = '" + str(root / "engine.zip") + "'", "$NextEngine = ''")
        code, got = self.pwsh_script(text_engine)
        self.assertEqual(code, 0, got)
        self.assertIn("match True", got)

    @unittest.skipUnless(PWSH, "needs pwsh")
    def test_package_reuse_only_accepts_recorded_outputs(self):
        root = self.folder()
        out, wt = root / "out", root / "wt"
        out.mkdir()
        (out / ".modavd-release.json").write_bytes(b"{}")
        (out / "ModAVD-0.50.0-win-x64.zip").write_bytes(b"old package")
        self.commit_files(wt, {"patches/BASE.md": b"old", "tools/example": b"old",
                               "manifests/a.xml": b"old", "incoming/a/1.patch": b"old"})
        (wt / "release").mkdir()
        (root / "logs").mkdir()
        text = self.ps_functions("release-chain.ps1", "Test-PackageReuse", "Test-PackageWorktree", "Get-PackageWorktreeKey",
                                 "Invoke-Git", "Sha", "Invoke-Package", "Test-Privacy", "Stop-Chain",
                                 "Restore-PackageDirs", "Save-PackageTransition", "Try-Git", "Ok", "Save-State", "Write-Lf") + f"""
$ErrorActionPreference = 'Stop'
$Output = '{out}'; $Version = '0.50.0'; $Wt = '{wt}'; $WorkRoot = $OutputRoot = $Scanner = '{root}'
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
        for name in ("unrecorded", "edited", "extra", "dirty", "staged"):
            self.assertIn(name + " False", result.splitlines(), result)

    def chain_env(self, root, extra=""):
        config = root / "local.psd1"
        config.write_text(f"@{{ EmuSrc = '{root / 'emu'}'; SrcRoot = '{root / 'src'}'; PrivateRules = '{root / 'rules.json'}'\n{extra}}}\n", encoding="utf-8")
        return {**os.environ, "MODAVD_TOOLS_CONFIG": str(config), "MODAVD_PRIVATE_RULES": str(root / "rules.json")}

    def run_script(self, root, env, script, *args):
        """A pubrel script on stand-in inputs (output as UTF-8, error text included)."""
        tokens = " ".join(a if re.fullmatch(r"-\w+", a) else "'" + a.replace("'", "''") + "'" for a in args)
        command = f"[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false); & '{HERE / script}' {tokens}"
        p = subprocess.run([self.PWSH, "-NoProfile", "-NonInteractive", "-Command", command], env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300)
        # PowerShell wraps an error's text at the console width and drops spaces there: compare with squash()
        return p.returncode, squash(p.stdout.decode("utf-8", "replace"))

    def run_chain(self, root, env, *args):
        return self.run_script(root, env, "release-chain.ps1", *args)

    @unittest.skipUnless(WINDOWS_PWSH, "needs Windows PowerShell 7 (the scripts use backslash paths)")
    def test_keep_incoming_preflight_checks_the_target_before_writing(self):
        root = self.folder()
        repo, work = root / "repo", root / "work"
        env = self.chain_env(root)
        base = ["-Build", "0.51", "-Version", "0.52.0", "-WorkRoot", str(work), "-Repository", str(repo),
                "-NoFetch", "-DryRun", "-Python", sys.executable, "-ManagerRepo", str(root / "m"),
                "-ExtrasRepo", str(root / "e"), "-ImeRepo", str(root / "i"), "-KernelsuRepo", str(root / "k"),
                "-InstallerApk", str(root / "ix.apk"), "-InstallerRepo", str(root / "ix")]
        tools = {f"tools/pubrel/{f}": (HERE / f).read_bytes() for f in
                 ("collect-changelog.ps1", "release.ps1", "release_tools.py", "release_ci.py")}
        collector = "tools/pubrel/collect-changelog.ps1"
        # The old branch can package a kept topic but cannot collect it. A comment is not a parameter.
        old = b"# -KeepIncoming\nparam([string]$Build)\nthrow 'do not run the collector during preflight'\n"
        self.commit_files(repo, {**tools, collector: old})
        branch = "refs/remotes/upstream/release/0.52"
        release.git(repo, "update-ref", branch, "HEAD")
        self.commit_files(repo, {collector: tools[collector]})
        self.main_here(repo)
        keep = ["-KeepIncoming", "windows-keymap-sequence-drag"]

        def check(expect, *extra):
            code, out = self.run_chain(root, env, *base, *extra)
            self.assertNotEqual(code, 0, out)
            for part in ("停在「preflight」", expect):
                self.assertIn(squash(part), out, out)
            self.assertNotIn(squash("1. 组件"), out, out)
            self.assertFalse((work / "chain-state.json").exists())
            return out

        out = check("不支持 -KeepIncoming", *keep)
        for part in (branch, "collect-changelog.ps1", "先同步"):
            self.assertIn(squash(part), out, out)
        self.assertFalse(work.exists())
        # Without the option or with an explicit compatible base, proceed to the usual launcher check.
        check("没有 LauncherApk")
        check("没有 LauncherApk", *keep, "-ModavdBase", "HEAD")
        release.git(repo, "update-ref", "-d", branch)
        check("没有 LauncherApk", *keep)  # fallback to upstream/main
        # A resumed worktree wins over both main and an explicit base, including local edits to its tools.
        wt = work / "ModAVD"
        (wt / collector).parent.mkdir(parents=True)
        for path, data in tools.items():
            (wt / path).write_bytes(data)
        (wt / collector).write_bytes(old)
        prior = set(work.rglob("*"))
        check("不支持 -KeepIncoming", *keep, "-ModavdBase", "HEAD")
        self.assertEqual(set(work.rglob("*")), prior)
        (wt / collector).write_bytes(tools[collector])
        (wt / "tools/pubrel/release_ci.py").write_bytes(b'KINDS = ("close", "comment", "keep")\n')
        check("release_ci.py", *keep)
        (wt / "tools/pubrel/release_ci.py").write_bytes(tools["tools/pubrel/release_ci.py"])
        check("没有 LauncherApk", *keep)

    @unittest.skipUnless(WINDOWS_PWSH, "needs Windows PowerShell 7 (the scripts use backslash paths)")
    def test_keep_incoming_preflight_uses_fetched_base(self):
        root = self.folder()
        upstream, repo, work = root / "upstream", root / "repo", root / "work"
        # Run the real chain with a stub launcher check. All fetches go to this local remote.
        here = root / "tools/pubrel"
        here.mkdir(parents=True)
        shutil.copy(HERE.parent / "local.ps1", here.parent)
        shutil.copy(HERE / "release-chain.ps1", here)
        (here / "release_tools.py").write_text(
            "import subprocess, sys\n"
            "if sys.argv[1] == 'launcher-check':\n"
            "    print('{\"version\":\"1\",\"commit\":\"0123456789ab\"}')\n"
            "else:\n"
            f"    raise SystemExit(subprocess.call([sys.executable, '-I', {str(HERE / 'release_tools.py')!r}, *sys.argv[1:]]))\n",
            encoding="utf-8")
        apk = root / "launcher.apk"
        apk.write_bytes(b"fixture")
        env = {**self.chain_env(root), "GIT_ALLOW_PROTOCOL": "file"}
        args = ["-Build", "0.51", "-Version", "0.52.0", "-WorkRoot", str(work), "-Repository", str(repo),
                "-DryRun", "-KeepIncoming", "drag", "-Python", sys.executable, "-ManagerRepo", str(repo),
                "-ExtrasRepo", str(repo), "-ImeRepo", str(repo), "-KernelsuRepo", str(repo),
                "-LauncherApk", str(apk), "-LauncherRepo", str(repo), "-InstallerApk", str(apk), "-InstallerRepo", str(repo)]
        collector = "tools/pubrel/collect-changelog.ps1"
        old = b"param([string]$Build)\n"
        self.commit_files(upstream, {collector: old})
        release.git(upstream, "checkout", "-qb", "release/0.52")
        release.git(root, "clone", "-q", "-o", "upstream", upstream, repo)
        current = {f"tools/pubrel/{f}": (HERE / f).read_bytes() for f in
                   ("collect-changelog.ps1", "release.ps1", "release_tools.py", "release_ci.py")}
        # Stale and unsupported -> updated and supported: advance to the next check (no tags).
        # The reverse must still stop before touching any component.
        for change, expected in [(current, "has no release tag"), ({collector: old}, "不支持 -KeepIncoming")]:
            self.commit_files(upstream, change)
            code, out = self.run_script(root, env, here / "release-chain.ps1", *args)
            self.assertNotEqual(code, 0, out)
            self.assertIn(squash(expected), out, out)
            self.assertNotIn(squash("1. 组件"), out, out)
            self.assertEqual(release.git(repo, "rev-parse", "upstream/release/0.52"), release.git(upstream, "rev-parse", "HEAD"))
            self.assertFalse((work / "chain-state.json").exists())

    @unittest.skipUnless(WINDOWS_PWSH, "needs Windows PowerShell 7 (the scripts use backslash paths)")
    def test_chain_stops_unregistered_window_before_release_side_effects(self):
        root = self.folder()
        fixture, baseline, source, lock = synthetic_window_source_baseline(root)
        script = fixture / "tools/pubrel/release-chain.ps1"
        fake = root / "bin"
        fake.mkdir()
        for name in ("git", "gh"):
            (fake / (name + ".cmd")).write_text(
                f'@echo off\necho called>"%~dp0{name}.called"\nexit /b 91\n', encoding="ascii")
        env = {**self.chain_env(root, f"Baseline = '{baseline}'\n"), "PATH": str(fake) + os.pathsep + os.environ["PATH"],
               "GIT_ALLOW_PROTOCOL": "file"}
        qemu = next(p for p in lock["projects"] if p["path"] == "external/qemu")
        archive, manifest, descriptor = ReleaseChecks().standalone_window_fixture(
            root, lambda items: {**items, release.WINDOW_SOURCE_MEMBER: json.dumps(lock).encode()}, version=lock["release_version"])
        descriptor["source"].update(repo=qemu["repo"], commit=qemu["commit"])
        release.save(manifest, descriptor)
        inputs = {p: p.read_bytes() for p in (archive, manifest)}
        work = root / "work"
        base = ["-Build", "0.54", "-WorkRoot", str(work), "-Python", sys.executable, "-Repository", str(fixture)]
        pair = ["-WindowArchive", str(archive), "-WindowManifest", str(manifest),
                "-WindowSource", str(source), "-Version", lock["release_version"]]
        code, out = self.run_script(root, env, script, *base, *pair)
        # Registry passed; stop at the next unrelated, intentionally unsatisfied configuration key.
        self.assertNotEqual(code, 0, out)
        self.assertIn(squash("No ManagerRepo"), out, out)
        self.assertFalse(work.exists())
        self.assertFalse(list(fake.glob("*.called")))
        target = baseline / "source/qtwebengine-everywhere-src-6.5.3.tar.xz"
        target.unlink()
        for extra, error in [
                (pair, target.name), (pair + ["-DryRun"], target.name),
                (pair[:-2], "requires explicit -Version"), (pair[:-4] + pair[-2:], "requires explicit -Version"),
                (pair[:-1] + ["1.0.1"], "source lock is for release"),
                (["-WindowArchive", str(archive)], "go together"), (["-WindowManifest", str(manifest)], "go together"),
                (["-WindowArchive", ""], "go together"),
        ]:
            with self.subTest(extra=extra):
                code, out = self.run_script(root, env, script, *base, *extra)
                self.assertNotEqual(code, 0, out)
                self.assertIn(squash("停在「preflight」"), out, out)
                self.assertIn(squash(error), out, out)
                self.assertNotIn(squash("1. 组件"), out, out)
                self.assertFalse(work.exists())
                self.assertFalse(list(fake.glob("*.called")))
                self.assertEqual({p: p.read_bytes() for p in inputs}, inputs)

        work.mkdir()
        state = work / "chain-state.json"
        previous = b'{"version":"0.54.0","stages":{"package":{"at":"saved"}}}'
        state.write_bytes(previous)
        code, out = self.run_script(root, env, script, *base, *pair)
        self.assertNotEqual(code, 0, out)
        self.assertIn(squash(target.name), out, out)
        self.assertEqual(list(work.iterdir()), [state])
        self.assertEqual(state.read_bytes(), previous)
        self.assertFalse(list(fake.glob("*.called")))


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
                    "-Manager", dummy, "-ManagerRepo", dummy, "-ExtrasRepo", dummy, "-Apk", dummy,
                    "-LauncherRepo", dummy, "-Baseline", dummy, "-Package", dummy, "-Force",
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
        launcher = root / "launcher"
        apk = root / "com.modavd.applist_2.apk"
        apk.write_bytes(b"synthetic launcher")
        self.commit_files(launcher, {
            "launcher/AndroidManifest.xml": (
                b'<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="com.modavd.applist" '
                b'android:versionCode="2" android:versionName="1.1.0"/>'),
            "launcher/src/com/modavd/applist/MainActivity.java": b"class MainActivity {}\n",
            "release/1.1.0.SHA256SUMS.txt": ReleaseChecks.sums_line(apk.name, apk.read_bytes()).encode(),
        })
        (fixture / "tools/pubrel/config/launcher.json").write_text(json.dumps({
            "version": "1.1.0", "version_code": 2, "commit": release.git(launcher, "rev-parse", "HEAD"),
        }), encoding="utf-8")
        (fixture / "tools/pubrel/config/components.SHA256SUMS.txt").write_text(
            ReleaseChecks.sums_line("components/" + apk.name, apk.read_bytes()), encoding="utf-8")
        (fixture / "tools/pubrel/chain-components.ps1").write_text(
            "[IO.File]::WriteAllText($env:MODAVD_TEST_COMPONENT_SENTINEL, 'entered components')\n", encoding="utf-8")
        # Blank folders are not tracked: add a small stand-in to keep each patch group present.
        for record in lock["projects"]:
            if "patch_group" in record:
                (fixture / "patches" / record["patch_group"] / "fixture.txt").write_text("synthetic", encoding="utf-8")
        previous_tag = "v0.53.0"
        # The startup guard reads the tools' checkout, before entering the release worktree.
        release.save(fixture / "tools/pubrel/config/changelog.json", [
            {"version": previous_tag, "build": "0.53.0", "min_automas": None,
             "changes": {"修复": ["Previous fixture release"]}},
        ])
        files = {p.relative_to(fixture).as_posix(): p.read_bytes() for p in fixture.rglob("*") if p.is_file()}
        files[".gitignore"] = b"__pycache__/\n"
        launcher_before=release.git(launcher,"rev-parse","HEAD")
        engine, next_meta = root / "engine.zip", root / "next.json"
        engine.write_bytes(b"unread synthetic engine")
        # This major release reuses the already-built Next engine.
        release.save(next_meta, {"artifact": {"marker": {"version": previous_tag[1:]}}})
        next_src = root / "next-source"
        next_src.mkdir()
        exe = fixture / "tools/pubrel/release-chain.ps1"
        modes = {
            "old-new": "不支持独立窗口参数",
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
                       "GIT_ALLOW_PROTOCOL": "file", "MODAVD_TEST_COMPONENT_SENTINEL": str(sentinel)}
                candidate = dict(files)
                if mode == "old-new":
                    candidate["tools/pubrel/release.ps1"] = b"param([string]$Version, [string]$WindowArchive)\n"
                elif mode in ("stale-new", "stale-resume"):
                    candidate["tools/build/window-source-lock.json"] = json.dumps({**lock, "release_version": "0.53.0"}).encode()
                self.commit_files(repo, candidate, previous_tag)
                self.main_here(repo)
                before = release.git(repo, "rev-parse", "HEAD")
                if mode.endswith("resume") and mode != "foreign-resume":
                    work.mkdir()
                    release.git(repo, "worktree", "add", "-q", "-b", "release-prep/1.0.0", str(wt), "HEAD")
                    if mode == "dirty-resume":
                        (wt / "tools/pubrel/release_tools.py").write_bytes(b"raise RuntimeError('unsafe edited tool ran')\n")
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
                    "-WorkRoot", str(work), "-ManagerRepo", str(repo), "-ExtrasRepo", str(repo), "-ImeRepo", str(repo),
                    "-KernelsuRepo", str(repo), "-InstallerApk", str(apk), "-InstallerRepo", str(launcher), "-LauncherRepo", str(launcher), "-LauncherApk", str(apk), "-Python", sys.executable,
                    "-NoFetch", "-DryRun", "-Until", "components", "-Sdk", str(root), "-NextSrc", str(next_src),
                    "-NextEngine", str(engine), "-NextEngineManifest", str(next_meta),
                    "-WindowArchive", str(archive), "-WindowManifest", str(manifest), "-WindowSource", str(source))
                code, out = self.run_script(root, env, exe, *args)
                self.assertIn(squash(expected), out, out)
                self.assertNotIn(squash("unsafe foreign tool ran"), out, out)
                self.assertNotIn(squash("unsafe edited tool ran"), out, out)
                if mode == "valid-new":
                    self.assertEqual(code, 0, out)
                    self.assertEqual(sentinel.read_text(encoding="utf-8"), "entered components")
                else:
                    self.assertNotEqual(code, 0, out)
                    self.assertFalse(sentinel.exists())
                    self.assertNotIn(squash("1. 组件改版本号"), out, out)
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
                    self.assertEqual(release.git(wt, "rev-parse", "HEAD"), merged)
                    self.assertEqual(sentinel.read_text(encoding="utf-8"), "entered components")
                self.assertEqual(release.git(repo, "rev-parse", "HEAD"), repo_before)
                self.assertEqual(release.git(launcher, "rev-parse", "HEAD"), launcher_before)
                if mode == "old-new":
                    self.assertFalse(wt.exists())
                if mode == "stale-resume":
                    self.assertEqual(release.git(wt, "rev-parse", "HEAD"), before)

    @unittest.skipUnless(WINDOWS_PWSH, "needs Windows PowerShell 7 (the scripts use backslash paths)")
    def test_chain_dry_run_stops_at_the_launcher_before_anything_else(self):
        root = self.folder()
        modavd = root / "modavd"
        self.commit_files(modavd, {"a": b"1"}, "v0.49.0")
        env = self.chain_env(root)
        base = ["-Build", "0.50", "-Version", "0.50.0", "-WorkRoot", str(root / "work"), "-Repository", str(modavd), "-NoFetch", "-DryRun",
                "-Python", sys.executable, "-ManagerRepo", str(root / "m"), "-ExtrasRepo", str(root / "e"), "-ImeRepo", str(root / "i"),
                "-KernelsuRepo", str(root / "k"), "-InstallerApk", str(root / "ix.apk"), "-InstallerRepo", str(root / "ix")]
        apk, repo = root / "launcher.apk", root / "launcher-clone"
        for name, extra, expect in [
                ("no apk", [], "没有 LauncherApk"),
                ("no repo", ["-LauncherApk", str(apk)], "没有 LauncherRepo"),
                ("apk missing", ["-LauncherApk", str(apk), "-LauncherRepo", str(repo)], "LauncherApk 指的文件不存在"),
        ]:
            code, out = self.run_chain(root, env, *base, *extra)
            self.assertNotEqual(code, 0, name)
            self.assertIn(squash("停在「preflight」"), out, (name, out))
            self.assertIn(squash(expect), out, (name, out))
            self.assertIn(squash("处理完再跑同一条命令"), out, name)
            # nothing after the check ran: no fetch, no previous tag, no component stage
            self.assertNotIn(squash("上一版"), out, name)
            self.assertNotIn(squash("1. 组件"), out, name)
        # present, but the real checker refuses them: the file name must be the pinned one
        apk.write_bytes(b"x")
        repo.mkdir()
        code, out = self.run_chain(root, env, *base, "-LauncherApk", str(apk), "-LauncherRepo", str(repo))
        self.assertNotEqual(code, 0)
        self.assertIn(squash("停在「preflight」"), out, out)
        self.assertIn(squash("应用列表桌面的 APK 与固定的源码或校验和不符"), out, out)
        self.assertIn(squash(f"Expected desktop APK {release.launcher_pin()['filename']}"), out, out)
        self.assertNotIn(squash("1. 组件"), out)
        # accepted (a stand-in checker in the release worktree, which the stages after it would use too): the chain goes on to stage 1
        stand_in = root / "work/ModAVD/tools/pubrel"
        stand_in.mkdir(parents=True)
        (stand_in / "release_tools.py").write_text('print(\'{"version": "1.1.0", "version_code": 2, "commit": "%s", "filename": "f.apk", "sha256": "s"}\')\n' % ("a" * 40), encoding="utf-8")
        code, out = self.run_chain(root, env, *base, "-LauncherApk", str(apk), "-LauncherRepo", str(repo))
        self.assertIn(squash("应用列表桌面 1.1.0（aaaaaaaaaaaa）：APK、源码提交、校验和都对得上"), out, out)
        self.assertIn(squash("上一版 v0.49.0"), out, out)
        self.assertIn(squash("1. 组件改版本号"), out, out)
        self.assertNotIn(squash("停在「preflight」"), out, out)

        # The real entry point must reject bad release versions before even starting the component stage.
        guard = base.copy()
        guard[guard.index("-Build") + 1] = "0.49"  # same Classic build, no new engine
        env["GIT_ALLOW_PROTOCOL"] = "file"
        for version, reason_args, expect in (
            ("1.0.0", [], "-MajorReason"),
            ("1.0.0", ["-MajorReason", "   "], "-MajorReason"),
            ("2.0.0", ["-MajorReason", "breaking changes"], "v1.0.0"),
            ("0.60.0", [], "版本号只动第三位"),
            ("0.48.0", [], "比上一版"),
        ):
            with self.subTest(version=version, reason_args=reason_args):
                guard[guard.index("-Version") + 1] = version
                code, out = self.run_chain(root, env, *guard, *reason_args,
                                           "-LauncherApk", str(apk), "-LauncherRepo", str(repo))
                self.assertNotEqual(code, 0, out)
                self.assertIn(squash(expect), out, out)
                self.assertNotIn(squash("1. 组件"), out, out)
                self.assertFalse((root / "work" / "components").exists())

    @unittest.skipUnless(WINDOWS_PWSH, "needs Windows PowerShell 7 (the scripts use backslash paths)")
    def test_chain_resume_reports_committed_withdrawal_at_changelog(self):
        root = self.folder()
        repos = self.repos(root)
        fake = root / "bin"
        fake.mkdir()
        # Only the read-only PR listing is expected; never invoke the host's gh.
        (fake / "gh.cmd").write_text('@echo off\nif not "%~1 %~2"=="pr list" exit /b 91\necho []\n', encoding="ascii")
        for repo in repos.values():
            release.git(repo, "remote", "add", "origin", "https://github.com/test-fork/synthetic.git")
        env = {**self.chain_env(root), "PATH": str(fake) + os.pathsep + os.environ["PATH"], "GIT_ALLOW_PROTOCOL": "file"}

        launcher, apk = root / "launcher", root / "com.modavd.applist_2.apk"
        apk.write_bytes(b"synthetic launcher")
        self.commit_files(launcher, {
            "launcher/AndroidManifest.xml": (
                b'<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="com.modavd.applist" '
                b'android:versionCode="2" android:versionName="1.1.0"/>'),
            "launcher/src/com/modavd/applist/MainActivity.java": b"class MainActivity {}\n",
            "release/1.1.0.SHA256SUMS.txt": ReleaseChecks.sums_line(apk.name, apk.read_bytes()).encode(),
        })
        pin = dict(version="1.1.0", version_code=2, commit=release.git(launcher, "rev-parse", "HEAD"))
        repo, work = root / "modavd", root / "work"
        guard = b"New-Item -ItemType File -Path (Join-Path $PSScriptRoot unexpected-stage) | Out-Null\nexit 92\n"
        self.commit_files(repo, {
            ".gitignore": b"__pycache__/\n",
            "tools/pubrel/release_tools.py": (HERE / "release_tools.py").read_bytes(),
            "scripts/checks.py": (HERE.parents[1] / "scripts/checks.py").read_bytes(),
            "scripts/launcher_compat.py": (HERE.parents[1] / "scripts/launcher_compat.py").read_bytes(),
            "scripts/window_source.py": (HERE.parents[1] / "scripts/window_source.py").read_bytes(),
            "tools/pubrel/config/launcher.json": json.dumps(pin).encode(),
            "tools/pubrel/config/components.SHA256SUMS.txt":
                ReleaseChecks.sums_line("components/" + apk.name, apk.read_bytes()).encode(),
            "tools/pubrel/collect-changelog.ps1": guard,
            "tools/pubrel/release.ps1": guard,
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
            "-ManagerRepo", repos["manager"], "-ExtrasRepo", repos["extras"], "-ImeRepo", repos["ime"],
            "-KernelsuRepo", repos["kernelsu"], "-InstallerApk", str(root / "installer.apk"),
            "-InstallerRepo", str(root / "installer"), "-LauncherApk", str(apk), "-LauncherRepo", str(launcher))
        self.assertNotEqual(code, 0, out)
        self.assertIn(squash(f"停在「changelog」：{wt} 工作树干净，但 HEAD {withdrawn} 和记录的打包状态不符"), out, out)
        self.assertIn(squash("请先核对 git log 和本轮状态文件"), out, out)
        self.assertNotIn(squash("git checkout HEAD -- manifests incoming"), out, out)
        self.assertNotIn(squash("5. 打包"), out, out)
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
                (["-NextBridgeSo", str(archive), "-NextGateSo", str(manifest)], "只能和 -NextEngine 一起用"),
                (["-NextEngine", str(archive), "-NextEngineManifest", str(manifest), "-NextGateSo", str(archive)], "要成对提供"),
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
        self.assertIn(squash("没有 LauncherApk"), out, out)
        # release.ps1 itself checks the same before it needs the SDK or the manager
        for extra, expect in [
                (["-NextBridgeSo", str(archive), "-NextGateSo", str(manifest)], "只能和 -NextEngine 一起用"),
                (["-NextEngine", str(archive), "-NextEngineManifest", str(manifest), "-NextGateSo", str(archive)], "要成对提供"),
                (["-NextEngine", str(archive)], "要一起给"),
                (["-NextEngine", str(root / "missing.zip"), "-NextEngineManifest", str(manifest)], "NextEngine 指的文件不存在"),
                (["-NextEngine", str(archive), "-NextEngineManifest", str(root / "missing.json")], "NextEngineManifest 指的文件不存在")]:
            code, out = self.run_script(root, env, "release.ps1", "-Build", "0.50", "-Version", "0.50.0",
                                        "-Sdk", str(root / "sdk"), "-Manager", str(root / "manager.zip"), *extra)
            self.assertNotEqual(code, 0, out)
            self.assertIn(squash(expect), out, out)

    @unittest.skipUnless(WINDOWS_PWSH, "needs Windows PowerShell 7 (the scripts use backslash paths)")
    def test_chain_components_table_has_the_desktop_row(self):
        root = self.folder()
        r = self.repos(root)
        env = self.chain_env(root)
        pin = release.launcher_pin()

        def table(*extra):
            command = (f"[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false); & '{HERE / 'chain-components.ps1'}' -Version 0.44.1 -NoFetch "
                       f"-WorkRoot '{root / 'work'}' -Python '{sys.executable}' -ManagerRepo '{r['manager']}' -ExtrasRepo '{r['extras']}' "
                       f"-ImeRepo '{r['ime']}' -KernelsuRepo '{r['kernelsu']}' " + " ".join(extra))
            p = subprocess.run([self.PWSH, "-NoProfile", "-NonInteractive", "-Command", command], env=env,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300)
            return p.returncode, p.stdout.decode("utf-8", "replace")

        code, out = table()
        self.assertEqual(code, 0, out)
        self.assertIn(f"应用列表桌面：固定 {pin['version']}（{pin['commit'][:12]}）；LauncherRepo 没有克隆", out)
        self.assertLess(out.index("管理器：上次"), out.index("应用列表桌面："))
        # a clone without the pinned commit: said, and the table still finishes (it never blocks)
        clone = root / "launcher"
        self.commit_files(clone, {"a": b"1"})
        release.git(clone, "update-ref", "refs/remotes/origin/main", "HEAD")
        code, out = table(f"-LauncherRepo '{clone}'")
        self.assertEqual(code, 0, out)
        self.assertIn("LauncherRepo 读不到 origin/main 或固定的提交", out)
        self.assertIn("没有要改的", out)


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
        """manifests/window.xml: every project comes from the 0.53.0 manifest (same path), the classic-only projects
        are gone, the three patched repositories come from the organisation's release/0.53."""
        window = ET.parse(release.WINDOW_MANIFEST).getroot()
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
        own = {p.get("path"): (p.get("name"), p.get("remote"), p.get("revision")) for p in window.findall("project")
               if p.get("remote") == "modavd"}
        self.assertEqual(own, {"external/qemu": ("ModAVDQemu", "modavd", "release/0.53"),
                               "hardware/google/gfxstream": ("ModAVDGfxstream", "modavd", "release/0.53"),
                               "external/crashpad": ("ModAVDCrashpad", "modavd", "release/0.53")})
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
                               "\n## 新一代引擎（`patches/next/`）\n")
        # no window shipped yet (0.54 is the first): nothing to compare
        base.write_text("# ModAVD 补丁\n\n## 新一代引擎（`patches/next/`）\n", encoding="utf-8")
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
        base.write_text("# ModAVD 补丁\n\n## 新一代引擎（`patches/next/`）\n\n说明。\n", encoding="utf-8")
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
                   "- `qemu/0.53.0` 的说明。\n\n## 新一代引擎（`patches/next/`）\n\n说明。\n")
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
        self.assertTrue(re.fullmatch(r"(?:next/|window/)?[a-z0-9_-]+/[a-z0-9][a-z0-9_.-]*", "window/qemu/0.54.0"))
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
        _, stop = release.component_table({}, "0.53.3", "0.53.0", entries("0.53.3"), engine_version="0.54.0")
        self.assertTrue(stop)
        lines, stop = release.component_table({}, "0.54.0", "0.53.0", entries("0.54.0"), engine_version="0.54.0")
        self.assertFalse(stop, stop)
        self.assertIn("  新引擎：成品按 0.54.0 编，本版重编", lines)

    def test_next_version_command_reads_the_engine(self):
        root = self.folder()
        repo, log = root / "modavd", root / "changelog.json"
        self.commit_files(repo, {"a": b"1"}, "v0.53.2")
        release.save(log, [{"version": "v0.53.2", "build": "0.53.0"}])
        cmd = [sys.executable, "-I", "-X", "utf8", str(HERE / "release_tools.py"), "next-version", "--build", "0.53",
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
