"""Assembling from published releases: pins, downloads, source archives, Git objects, comparison. No network."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock
import zipfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "scripts")]
import compare_package as compare
import package_inputs as inputs
import privacy
import release_tools as release


def sha(data):
    return hashlib.sha256(data).hexdigest()


def pins(**changes):
    part = {"repo": "ModAVD/ModAVDPrebuilts", "tag": "engine-win-x64-v1.2.3", "files": {"a.zip": "0" * 64}}
    return {"schema": 1, "version": "1.2.3", "win-x64": {name: dict(part) for name in inputs.PARTS}, **changes}


def bundle(path, files):
    with zipfile.ZipFile(path, "w") as z:
        for name, data in files:
            z.writestr(name, data)
    return path


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid",
                           "-c", "core.autocrlf=false", *args], check=True, capture_output=True, encoding="utf-8").stdout.strip()


class Pins(unittest.TestCase):
    def test_registered_file_is_valid(self):
        raw = inputs.PINS.read_text(encoding="utf-8")
        data, parts = inputs.load_pins(raw, json.loads(raw)["version"], "win-x64")
        self.assertRegex(data["content"], r"^[0-9a-f]{40}$")
        self.assertEqual(set(parts), set(inputs.PARTS))

    def test_refuses_what_is_not_pinned_exactly(self):
        inputs.load_pins(json.dumps(pins()), "1.2.3", "win-x64")
        broken = []
        for key, value in (("repo", "someone/else"), ("repo", "ModAVD/../x"), ("tag", "a/b"), ("tag", ""), ("files", {}),
                           ("files", {"../a.zip": "0" * 64}), ("files", {"a.zip": "0" * 63}), ("files", {"a.zip": None})):
            data = pins()
            data["win-x64"]["engine"][key] = value
            broken.append(data)
        missing = pins()
        del missing["win-x64"]["window"]
        for data in broken + [missing, pins(schema=2), pins(version="1.2.4")]:
            with self.subTest(data=data), self.assertRaises(ValueError):
                inputs.load_pins(json.dumps(data), "1.2.3", "win-x64")
        with self.assertRaises(ValueError):
            inputs.load_pins(json.dumps(pins()), "1.2.3", "linux-x64")


class Files(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)

    def test_download_must_match_its_pin(self):
        source = self.dir / "source"
        source.write_bytes(b"published")
        target = self.dir / "target"
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            inputs.fetch(source.as_uri(), target, sha(b"something else"))
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["source"])
        inputs.fetch(source.as_uri(), target, sha(b"published"))
        self.assertEqual(target.read_bytes(), b"published")
        # Right already: not asked for again. Wrong: replaced.
        with mock.patch.object(inputs.urllib.request, "urlopen", side_effect=AssertionError):
            inputs.fetch(source.as_uri(), target, sha(b"published"))
        target.write_bytes(b"damaged")
        inputs.fetch(source.as_uri(), target, sha(b"published"))
        self.assertEqual(target.read_bytes(), b"published")

    def test_download_gives_up_after_its_attempts(self):
        with mock.patch.object(inputs.urllib.request, "urlopen", side_effect=OSError("offline")) as asked, \
                mock.patch.object(inputs.time, "sleep"), self.assertRaisesRegex(RuntimeError, "offline"):
            inputs.fetch("https://example.invalid/a.zip", self.dir / "a.zip", "0" * 64)
        self.assertEqual(asked.call_count, 3)

    def test_source_archives_come_out_by_name_and_hash(self):
        first = bundle(self.dir / "1.zip", [("top/a.tar", b"old a"), ("top/b.tar", b"b"), ("top/extra", b"x")])
        second = bundle(self.dir / "2.zip", [("a.tar", b"a")])
        out = self.dir / "out"
        inputs.take_members([first, second], {"a.tar": sha(b"a"), "b.tar": sha(b"b")}, out)
        self.assertEqual({p.name: p.read_bytes() for p in out.iterdir()}, {"a.tar": b"a", "b.tar": b"b"})
        with self.assertRaisesRegex(ValueError, "a.tar"):
            inputs.take_members([first], {"a.tar": sha(b"a")}, self.dir / "other")
        self.assertEqual(list((self.dir / "other").iterdir()), [])

    def test_source_archive_made_from_its_commit(self):
        source = self.dir / "source"
        source.mkdir()
        git(source, "init", "-q")
        git(source, "config", "uploadpack.allowAnySHA1InWant", "true")
        (source / "a.txt").write_bytes(b"line\n")
        git(source, "add", "-A")
        git(source, "commit", "-qm", "source")
        commit = git(source, "rev-parse", "HEAD")
        out = self.dir / "out"
        out.mkdir()
        record = {"url": source.as_uri(), "git_commit": commit, "sha256": "0" * 64}
        with self.assertRaisesRegex(ValueError, "next-source-lock.json has 0000") as wrong:
            inputs.archive_commit("tools-x.tar", record, out)
        self.assertEqual(list(out.iterdir()), [])
        record["sha256"] = re.search(r"gives SHA-256 ([0-9a-f]{64})", str(wrong.exception))[1]
        inputs.archive_commit("tools-x.tar", record, out)
        self.assertEqual([p.name for p in out.iterdir()], ["tools-x.tar"])
        with tarfile.open(out / "tools-x.tar") as tar:
            self.assertEqual({m.name: tar.extractfile(m).read() for m in tar if m.isfile()}, {"tools-x/a.txt": b"line\n"})

    def test_locked_commit_without_a_checkout(self):
        source = self.dir / "source"
        source.mkdir()
        git(source, "init", "-q")
        git(source, "config", "uploadpack.allowFilter", "true")
        git(source, "config", "uploadpack.allowAnySHA1InWant", "true")
        (source / "COPYING").write_bytes(b"license\n")
        git(source, "add", "-A")
        git(source, "commit", "-qm", "locked")
        locked = git(source, "rev-parse", "HEAD")
        (source / "COPYING").write_bytes(b"later\n")
        git(source, "commit", "-qam", "later")
        dest = self.dir / "dest"
        inputs.fetch_commit(source.as_uri(), locked, dest, ["COPYING"])
        inputs.window_source.prove_project(dest, locked)
        # As the registration check reads it: offline
        self.assertEqual(inputs.window_source.git_bytes(dest, "cat-file", "blob", f"{locked}:COPYING"), b"license\n")
        self.assertEqual([p.name for p in dest.iterdir()], [".git"])

    def test_comparison_names_every_difference(self):
        old = compare.members(bundle(self.dir / "old.zip", [("same", b"1"), ("changed", b"2"), ("gone", b"3")]))
        new = compare.members(bundle(self.dir / "new.zip", [("changed", b"x"), ("same", b"1"), ("added", b"4")]))
        self.assertEqual(compare.differences(new, old), ["missing    gone", "extra      added", "different  changed"])
        self.assertEqual(compare.differences(old, old), [])
        with self.assertRaises(ValueError):
            compare.members(bundle(self.dir / "empty.zip", []))

    def test_comparison_only_excuses_generated_texts(self):
        def package(name, notice, program, extra=None):
            files = {"LICENSES/NOTICE.txt": notice, "ModAVD.exe": program, **(extra or {})}
            manifest = {"version": "1.2.3", "files": {n: {"size": len(d), "sha256": sha(d)} for n, d in files.items()}}
            return bundle(self.dir / name, [*files.items(), ("modavd-manifest.json", json.dumps(manifest))])
        published = package("published.zip", b"old text", b"program")
        self.assertEqual(compare.compare(package("same.zip", b"old text", b"program"), published), ([], [], 3))
        self.assertEqual(compare.compare(package("text.zip", b"new text", b"program"), published),
                         ([], ["different  LICENSES/NOTICE.txt", "different  modavd-manifest.json"], 3))
        failures, _, _ = compare.compare(package("program.zip", b"new text", b"changed"), published)
        self.assertEqual(failures, ["different  ModAVD.exe", "different  modavd-manifest.json"])
        lock = "ModAVD-1.2.3-sources/next-source-lock.json"
        before, after = (bundle(self.dir / n, [(lock, d), ("ModAVD-1.2.3-sources/a.tar", b"a")]) for n, d in (("s1.zip", b"1"), ("s2.zip", b"2")))
        self.assertEqual(compare.compare(after, before), ([], ["different  " + lock], 2))
        # A source file that was registered after the release is expected, any other new one is not.
        with mock.patch.object(compare.next_sources, "load_lock", return_value={"assets": {"new.tar": {}}}):
            built = bundle(self.dir / "s3.zip", [(lock, b"1"), *((f"ModAVD-1.2.3-sources/{n}.tar", b"a") for n in ("a", "new", "other"))])
            self.assertEqual(compare.compare(built, before)[:2],
                             (["extra      ModAVD-1.2.3-sources/other.tar"], ["extra      ModAVD-1.2.3-sources/new.tar"]))
        # A generated text that is gone or new is not excused.
        failures, _, _ = compare.compare(package("extra.zip", b"old text", b"program", {"sdk/emulator/NOTICE.txt": b"x"}), published)
        self.assertIn("extra      sdk/emulator/NOTICE.txt", failures)

    def test_public_rules_scan_says_so(self):
        out = self.dir / "package"
        for name in ("release/a.txt", "patches/a.patch", "source/a.txt", "SHA256SUMS.txt", "release-assets.json",
                     "release-notes.md", "logs/x"):
            (out / name).parent.mkdir(parents=True, exist_ok=True)
            (out / name).write_text("plain\n", encoding="utf-8")
        with mock.patch.object(privacy, "PRIVATE_RULES_LOADED", False):
            with self.assertRaisesRegex(ValueError, "Private privacy rules not loaded"):
                release.privacy_release(SimpleNamespace(output=str(out), private_rules=None))
            release.privacy_release(SimpleNamespace(output=str(out), private_rules=None, public_rules_only=True))
            self.assertEqual(release.load(out / "logs/privacy.json")["rules"], "public")
        with mock.patch.object(privacy, "PRIVATE_RULES_LOADED", True), self.assertRaises(ValueError):
            release.privacy_release(SimpleNamespace(output=str(out), private_rules=None, public_rules_only=True))


if __name__ == "__main__":
    unittest.main()
