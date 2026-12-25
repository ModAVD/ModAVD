"""Assembling from published releases: pins, downloads, source archives, Git objects, comparison. No network."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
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
        # A generated text that is gone or new is not excused.
        failures, _, _ = compare.compare(package("extra.zip", b"old text", b"program", {"sdk/emulator/NOTICE.txt": b"x"}), published)
        self.assertIn("extra      sdk/emulator/NOTICE.txt", failures)

    def test_single_package_of_an_old_release_compares_with_the_full_one(self):
        """Up to 0.59.0 the only package had the community interfaces and listed them; now the full one has the same files,
        a notice of its own for them and the standard manifest. Only that is expected, not one changed file."""
        ui = {"community_nuxtui": {"ModAVD-NuxtUI(beta).exe": b"nuxt", "LICENSES/ModAVD-NuxtUI-NOTICE.txt": b"n"},
              "community_flutter": {"ModAVD-FlutterUI(beta).exe": b"flutter", "ui/flutter/a.dll": b"a"}}
        community = {n: d for files in ui.values() for n, d in files.items()}

        def record(files):
            return {n: {"size": len(d), "sha256": sha(d)} for n, d in files.items()}

        def package(name, files, listed, components, **manifest):
            data = {"version": "0.59.0", "files": record(listed), "components": components, **manifest}
            return bundle(self.dir / name, [*files.items(), ("modavd-manifest.json", json.dumps(data))])
        program = {"ModAVD.exe": b"program"}
        manager = {"manager": {"files": record(program)}}
        old_files = {**program, **community, "LICENSES/NOTICE.txt": b"everything"}
        old_components = {**manager, **{k: {"files": record(v)} for k, v in ui.items()}}
        old = package("old.zip", old_files, old_files, old_components)
        standard = {**program, "LICENSES/NOTICE.txt": b"standard"}
        notice = {"LICENSES/ModAVD-community-NOTICE.txt": b"community"}
        full = package("full.zip", {**standard, **community, **notice}, standard, manager)
        expected = ["different  LICENSES/NOTICE.txt", "extra      LICENSES/ModAVD-community-NOTICE.txt", "different  modavd-manifest.json"]
        self.assertEqual(compare.compare(full, old, single=True), ([], expected, 7))
        # Between two releases that both have two packages, none of that is expected.
        self.assertEqual(compare.compare(full, old)[0], ["extra      LICENSES/ModAVD-community-NOTICE.txt", "different  modavd-manifest.json"])

        def failures(files, listed=standard, components=manager, published=old, **manifest):
            return compare.compare(package("bad.zip", files, listed, components, **manifest), published, single=True)[0]
        good = {**standard, **community, **notice}
        self.assertEqual(failures({**good, "ui/flutter/a.dll": b"b"}), ["different  ui/flutter/a.dll"])
        self.assertEqual(failures({n: d for n, d in good.items() if n != "ui/flutter/a.dll"}), ["missing    ui/flutter/a.dll"])
        self.assertEqual(failures({**good, "ui/flutter/new.dll": b"x"}), ["extra      ui/flutter/new.dll"])
        self.assertEqual(failures({**standard, **notice}), [f"missing    {n}" for n in sorted(community)])
        changed = {**standard, "ModAVD.exe": b"changed"}
        self.assertEqual(failures({**good, **changed}, changed, {"manager": {"files": record({"ModAVD.exe": b"changed"})}}),
                         ["different  ModAVD.exe", "different  modavd-manifest.json"])
        # The manifest is only excused for the interfaces' own records.
        self.assertEqual(failures(good, min_updater="v0.1.0"), ["different  modavd-manifest.json"])
        self.assertEqual(failures(good, {**standard, "ModAVD-NuxtUI(beta).exe": b"nuxt"}), ["different  modavd-manifest.json"])
        self.assertEqual(failures(good, components={}), ["different  modavd-manifest.json"])
        wrong = package("wrong.zip", {**old_files, "ui/flutter/a.dll": b"b"}, old_files, old_components)
        with self.assertRaisesRegex(ValueError, "ui/flutter/a.dll is not registered as shipped"):
            failures({**good, "ui/flutter/a.dll": b"b"}, published=wrong)

    def test_comparison_picks_the_package_by_the_published_checksums(self):
        built = self.dir / "built"
        built.mkdir()
        names = {}

        def published(version, *kinds):
            sums = self.dir / f"{version}.SHA256SUMS.txt"
            sums.write_text("".join(f"{'0' * 64}  ModAVD-{version}-{k}.zip\n" for k in kinds), encoding="utf-8")
            names.clear()

            def one(path, _, single):
                names[path.name] = single
                return [], [], 1
            with mock.patch.object(compare, "fetch"), mock.patch.object(compare, "compare", side_effect=one), \
                    mock.patch.object(sys, "argv", ["x", "--version", version, "--built", str(built), "--sums", str(sums)]), \
                    mock.patch("builtins.print"):
                self.assertEqual(compare.main(), 0)
            return dict(names)
        self.assertEqual(published("0.59.0", "win-x64", "sources"),
                         {"ModAVD-0.59.0-win-x64-full.zip": True, "ModAVD-0.59.0-sources.zip": False})
        self.assertEqual(published("0.60.0", "win-x64-full", "win-x64", "sources"),
                         {f"ModAVD-0.60.0-{k}.zip": False for k in ("win-x64-full", "win-x64", "sources")})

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
