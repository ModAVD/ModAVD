"""Assembling from published releases: pins, downloads, source archives, Git objects, comparison. No network."""
import hashlib
import io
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

ROOT = Path(__file__).resolve().parents[2]
PUBREL = ROOT / "tools/pubrel"
sys.path[:0] = [str(PUBREL), str(ROOT / "scripts")]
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
        _, parts = inputs.load_pins(raw, json.loads(raw)["version"], "win-x64")
        self.assertEqual(set(parts), set(inputs.PARTS))

    def test_refuses_what_is_not_pinned_exactly(self):
        # Without `content` until that version is published
        for data in (pins(), pins(content="0" * 40)):
            inputs.load_pins(json.dumps(data), "1.2.3", "win-x64")
        broken = [pins(content=value) for value in ("main", "0" * 39, None, "")]
        for key, value in (("repo", "someone/else"), ("repo", "ModAVD/../x"), ("tag", "a/b"), ("tag", ""), ("files", {}),
                           ("files", {"../a.zip": "0" * 64}), ("files", {"a.zip": "0" * 63}), ("files", {"a.zip": None})):
            data = pins()
            data["win-x64"]["engine"][key] = value
            broken.append(data)
        missing = pins()
        del missing["win-x64"]["window"]
        for data in broken + [missing, pins(schema=2), pins(version="1.2.4"), pins(version="1.10.0"), pins(version=None)]:
            with self.subTest(data=data), self.assertRaises(ValueError):
                inputs.load_pins(json.dumps(data), "1.2.3", "win-x64")
        with self.assertRaises(ValueError):
            inputs.load_pins(json.dumps(pins()), "1.2.3", "linux-x64")

    def test_windows_builds_that_were_not_made_again_stay_registered(self):
        for version in ("1.2.3", "1.2.4", "1.10.0", "2.0.0"):
            inputs.load_pins(json.dumps(pins()), version, "win-x64")

    def test_macos_package_is_a_zip(self):
        names = ["ModAVD-1.2.3-macos-arm64.zip", "ModAVD-1.2.3-macos-arm64-sources.tar.gz"]
        entry = {"repo": "ModAVD/ModAVD", "tag": "package-macos-arm64-v1.2.3", "files": {n: "0" * 64 for n in names}}
        both = {**self.linux(), "macos-arm64": {"version": "1.2.3", "package": entry}}
        for platform, tag in (("macos-arm64", "package-macos-arm64-v1.2.3"), ("linux-x64", "package-linux-x64-v1.2.3")):
            self.assertEqual(inputs.load_pins(json.dumps(both), "1.2.3", platform)[1]["package"]["tag"], tag)
        entry["files"] = {n.replace(".zip", ".dmg"): "0" * 64 for n in names}
        with self.assertRaisesRegex(ValueError, "needs exactly ModAVD-1.2.3-macos-arm64.zip and"):
            inputs.load_pins(json.dumps(both), "1.2.3", "macos-arm64")

    def linux(self, version="1.2.3", **groups):
        names = [f"ModAVD-1.2.3-linux-x64{kind}.tar.gz" for kind in ("", "-sources")]
        package = {"repo": "ModAVD/ModAVDPrebuilts", "tag": "package-linux-x64-v1.2.3", "files": {n: "0" * 64 for n in names}}
        return pins(version="1.0.0", **{"linux-x64": {"version": version, "package": package, **groups}})

    def test_section_without_a_version(self):
        """Its files have no version in their names, and it is no section of any release."""
        data = self.linux()
        del data["linux-x64"]["version"]
        with self.assertRaisesRegex(ValueError, "needs exactly ModAVD-linux-x64.tar.gz and ModAVD-linux-x64-sources.tar.gz"):
            inputs.load_pins(json.dumps(data), "0.0.0", "linux-x64")
        files = data["linux-x64"]["package"]["files"] = {"ModAVD-linux-x64.tar.gz": "0" * 64, "ModAVD-linux-x64-sources.tar.gz": "0" * 64}
        self.assertEqual(inputs.load_pins(json.dumps(data), "0.0.0", "linux-x64")[1]["package"]["files"], files)
        with self.assertRaises(inputs.PlatformVersionMismatch):
            inputs.load_pins(json.dumps(data), "1.2.3", "linux-x64")
        data["linux-x64"]["version"] = "0.0.0"
        with self.assertRaisesRegex(ValueError, "leave the version of linux-x64 out"):
            inputs.load_pins(json.dumps(data), "0.0.0", "linux-x64")

    def test_linux_section_is_for_one_version(self):
        entry = {"repo": "ModAVD/ModAVD-FlutterUI", "tag": "v1.0.0", "files": {"ui.tar.gz": "1" * 64}}
        _, parts = inputs.load_pins(json.dumps(self.linux(flutterui=entry)), "1.2.3", "linux-x64")
        self.assertEqual(set(parts), {"package", "flutterui"})
        # Windows does not see it.
        self.assertEqual(set(inputs.load_pins(json.dumps(self.linux()), "1.2.3", "win-x64")[1]), set(inputs.PARTS))
        wrong_name = self.linux()
        files = wrong_name["linux-x64"]["package"]["files"]
        files["ModAVD-1.2.3-linux-x64.zip"] = files.pop("ModAVD-1.2.3-linux-x64.tar.gz")
        for data in (self.linux(version="1.2.2"), self.linux(version="1.2.4"), self.linux(version=None), self.linux(package=None),
                     self.linux(package={**entry, "files": {}}), self.linux(flutterui={**entry, "repo": "someone/else"}),
                     self.linux(flutterui={**entry, "files": {"ui.tar.gz": "1"}}), self.linux(**{"../x": entry}), wrong_name,
                     pins(**{"linux-x64": {"version": "1.2.3"}})):
            with self.subTest(data=data["linux-x64"]), self.assertRaises(ValueError):
                inputs.load_pins(json.dumps(data), "1.2.3", "linux-x64")


class Files(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)

    def test_download_must_match_its_pin(self):
        source = self.dir / "source"
        source.write_bytes(b"published")
        target = self.dir / "target"
        with mock.patch.object(inputs.time, "sleep"), \
                self.assertRaisesRegex(RuntimeError, f"SHA-256 is {sha(b'published')}, expected {sha(b'something else')}"):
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

    def test_download_that_breaks_off_is_tried_again(self):
        # http.client ends a body that is shorter than its Content-Length without an error.
        with mock.patch.object(inputs.urllib.request, "urlopen", side_effect=[io.BytesIO(b"publ"), io.BytesIO(b"published")]), \
                mock.patch.object(inputs.time, "sleep"):
            inputs.fetch("https://example.invalid/a.zip", self.dir / "a.zip", sha(b"published"))
        self.assertEqual({p.name: p.read_bytes() for p in self.dir.iterdir()}, {"a.zip": b"published"})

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

    def run_main(self, data, *options):
        """package_inputs.py on this table; {folder it downloads to: files}"""
        table, seen = self.dir / "table.json", {}
        table.write_text(json.dumps(data), encoding="utf-8")
        with mock.patch.object(inputs, "PINS", table), mock.patch.object(sys, "argv", ["x", "--output", str(self.dir / "out"), *options]), \
                mock.patch.object(inputs, "download", side_effect=lambda parts, root: seen.update(parts)), \
                mock.patch.object(inputs, "window_proof") as proof, mock.patch.object(inputs, "take_members") as members, \
                mock.patch("sys.stderr", io.StringIO()):
            inputs.main()
        self.assertFalse(members.called)
        return set(seen), [call.args[1] for call in proof.call_args_list]

    def test_parts_are_taken_alone(self):
        self.assertEqual(self.run_main(pins(), "--version", "1.2.4", "--parts", "engine,shared"), ({"engine", "shared"}, []))
        self.assertEqual(self.run_main(pins(), "--version", "1.2.4", "--parts", "window-source", "--content", "x"), (set(), ["1.2.4"]))
        entry = {"repo": "ModAVD/ModAVDPrebuilts", "tag": "window-linux-x64-v1.2.3", "files": {"window.tar.gz": "1" * 64}}
        data = Pins.linux(None, window=entry)
        linux = ("--version", "1.2.3", "--platform", "linux-x64")
        # The author's inputs are everything but the finished package; the release takes that alone.
        self.assertEqual(self.run_main(data, *linux), ({"window"}, []))
        self.assertEqual(self.run_main(data, *linux, "--parts", "package"), ({"package"}, []))
        named = Pins.linux(None, baseline=entry)
        self.assertEqual(self.run_main(named, *linux), ({"baseline"}, []))
        for options in (("--version", "1.2.3", "--parts", "engine,other"), ("--version", "1.2.3", "--parts", "window-source"),
                        ("--version", "1.2.3"), (*linux, "--parts", "window-source")):
            with self.subTest(options=options), self.assertRaises(SystemExit):
                self.run_main(data, *options)

    def test_baseline_is_laid_out_alone(self):
        table = self.dir / "table.json"
        table.write_text(json.dumps(pins()), encoding="utf-8")

        def run(parts):
            out, seen = self.dir / parts, []

            def download(parts, root):
                seen.extend(parts)
                for name in parts:
                    (root / name).mkdir(parents=True)
            with mock.patch.object(inputs, "PINS", table), mock.patch.object(inputs, "download", side_effect=download), \
                    mock.patch.object(sys, "argv", ["x", "--version", "1.2.4", "--output", str(out), "--parts", parts]), \
                    mock.patch.object(inputs, "take_members", side_effect=lambda bundles, wanted, dest: dest.mkdir(parents=True)) as members, \
                    mock.patch.object(inputs, "archive_commit"), mock.patch.object(inputs, "window_proof") as proof, mock.patch("builtins.print"):
                inputs.main()
            self.assertFalse(proof.called)
            self.assertEqual([call.args[0][0].parent.name for call in members.call_args_list], ["sources", "next-sources"])
            self.assertTrue((out / "baseline/SHA256SUMS-sources.txt").read_text(encoding="utf-8"))
            return sorted(seen), sorted(p.name for p in out.iterdir())
        self.assertEqual(run("baseline"), (["next-sources", "sources"], ["baseline"]))
        self.assertEqual(run("baseline,sources"), (["next-sources", "sources"], ["baseline", "sources"]))

    def test_window_of_an_earlier_release_brings_its_package(self):
        content = self.dir / "content"
        content.mkdir()
        git(content, "init", "-q")
        (content / "release").mkdir()
        (content / "release/1.2.0.SHA256SUMS.txt").write_text("a" * 64 + "  ModAVD-1.2.0-win-x64.zip\n", encoding="utf-8")
        git(content, "add", "-A")
        git(content, "commit", "-qm", "release")
        git(content, "tag", "v1.2.0")
        out = self.dir / "out"
        (out / "window").mkdir(parents=True)

        def proof(built, version):
            (out / "window/window-runtime-manifest.json").write_text(json.dumps({"version": built}), encoding="utf-8")
            with mock.patch.object(inputs, "window_objects") as objects, mock.patch.object(inputs, "fetch") as fetch:
                inputs.window_proof(content, version, out)
            return objects.call_args.args[1], [(c.args[0].rsplit("/", 2)[1:], c.args[2]) for c in fetch.call_args_list]
        self.assertEqual(proof("1.2.3", "1.2.3"), ("1.2.3", []))
        # The lock on the branch still names the release the window was built for.
        self.assertEqual(proof("1.2.0", "1.2.3"), ("1.2.0", [(["v1.2.0", "ModAVD-1.2.0-win-x64.zip"], "a" * 64)]))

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

    def test_comparison_reads_the_archive_of_own_sources(self):
        def sources(name, files, link="a.txt"):
            raw = io.BytesIO()
            with tarfile.open(fileobj=raw, mode="w:xz") as tar:
                for path, data in files.items():
                    info = tarfile.TarInfo("modavd-src/" + path)
                    info.size = len(data)
                    tar.addfile(info, io.BytesIO(data))
                info = tarfile.TarInfo("modavd-src/link")
                info.type, info.linkname = tarfile.SYMTYPE, link
                tar.addfile(info)
            top = "ModAVD-1.2.3-sources/"
            return bundle(self.dir / name, [(top + "SHA256SUMS.txt", sha(raw.getvalue())), (top + "modavd-src.tar.xz", raw.getvalue())])
        inside = "ModAVD-1.2.3-sources/modavd-src.tar.xz/modavd-src/"
        files = {"NOTICE": b"old", "ModAVD-NuxtUI/a.txt": b"a", "ModAVDManager/b.txt": b"b"}
        published = sources("published.zip", files)
        self.assertEqual(compare.compare(sources("text.zip", {**files, "NOTICE": b"new"}), published),
                         ([], ["different  ModAVD-1.2.3-sources/SHA256SUMS.txt", f"different  {inside}NOTICE"], 5))
        for built, expected in ((sources("gone.zip", {n: d for n, d in files.items() if "NuxtUI" not in n}), "missing    " + inside + "ModAVD-NuxtUI/a.txt"),
                                (sources("changed.zip", {**files, "ModAVDManager/b.txt": b"x"}), "different  " + inside + "ModAVDManager/b.txt"),
                                (sources("link.zip", files, "b.txt"), "different  " + inside + "link")):
            self.assertEqual(compare.compare(built, published)[0], [expected])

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

        def published(version, *kinds, broken=None):
            sums = self.dir / f"{version}.SHA256SUMS.txt"
            sums.write_text("".join(f"{'0' * 64}  ModAVD-{version}-{k}.zip\n" for k in kinds), encoding="utf-8")
            names.clear()

            def one(path, _, single):
                names[path.name] = single
                return ["different  x"] if path.name == broken else [], [], 1
            with mock.patch.object(compare, "fetch"), mock.patch.object(compare, "compare", side_effect=one), \
                    mock.patch.object(sys, "argv", ["x", "--version", version, "--built", str(built), "--sums", str(sums)]), \
                    mock.patch("builtins.print"):
                self.assertEqual(compare.main(), 1 if broken else 0)
            return dict(names)
        self.assertEqual(published("0.59.0", "win-x64", "sources"),
                         {"ModAVD-0.59.0-win-x64-full.zip": True, "ModAVD-0.59.0-sources.zip": False})
        self.assertEqual(published("0.60.0", "win-x64-full", "win-x64", "sources"),
                         {f"ModAVD-0.60.0-{k}.zip": False for k in ("win-x64-full", "win-x64", "sources")})
        # Another platform's files are not assembled here.
        self.assertEqual(set(published("0.60.0", "win-x64-full", "win-x64", "sources", "linux-x64")),
                         {f"ModAVD-0.60.0-{k}.zip" for k in ("win-x64-full", "win-x64", "sources")})
        # One package that differs fails the workflow, also when the ones after it are the same.
        published("0.60.0", "win-x64-full", "win-x64", "sources", broken="ModAVD-0.60.0-win-x64.zip")

    def test_source_lock_text_is_excused_but_not_the_sources_it_names(self):
        top = "ModAVD-1.2.3-sources/"
        def sources(name, lock, archive):
            return bundle(self.dir / name, [(top + "next-source-lock.json", lock), (top + "ffmpeg-8.0.tar.xz", archive)])
        published = sources("published.zip", b"old description", b"source")
        self.assertEqual(compare.compare(sources("lock.zip", b"new description", b"source"), published),
                         ([], [f"different  {top}next-source-lock.json"], 2))
        failures, _, _ = compare.compare(sources("changed.zip", b"new description", b"other source"), published)
        self.assertEqual(failures, [f"different  {top}ffmpeg-8.0.tar.xz"])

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

    def test_own_home_folder_is_found_in_any_spelling(self):
        slash = chr(92)
        users, name = "Us" + "ers", "Buildhost"
        home = "C:" + slash + users + slash + name
        with mock.patch.object(privacy.Path, "is_absolute", return_value=True), \
                mock.patch.object(privacy.Path, "parts", new_callable=mock.PropertyMock, return_value=("C:" + slash, users, name)):
            pattern, prefixes = privacy.own_home_rule(home)
        self.assertEqual(prefixes, [users])
        rule = re.compile(pattern, re.I)
        for text in (home, home.lower() + slash + "x", home.replace(slash, slash * 2), home.replace(slash, "/"), f"/c/{users}/{name}/x",
                     f"/mnt/c/{users}/{name}", f"C:{slash}{users}{slash}BUILDH~1{slash}AppData", home + ".",
                     f"C%3A%5C{users}%5C{name}%5Cx", f"%2fc%2f{users}%2f{name}", f"file:///C%3A/{users}/{name}"):
            self.assertTrue(rule.search(text), text)
        for text in (home + "2", f"C:{slash}{users}{slash}runneradmin", f"{name} at work", f"{slash}{users}", home.replace(name, "My" + name)):
            self.assertFalse(rule.search(text), text)

    def test_own_home_folder_needs_an_exception_of_its_own(self):
        """An exception for `user-path` excuses that rule only, one for the home folder has to pin the file, and the report
        says what was looked for."""
        out, users = self.dir / "package", "Us" + "ers"
        for name in ("release/a.txt", "patches/a.patch", "source/a.txt", "SHA256SUMS.txt", "release-assets.json", "release-notes.md"):
            (out / name).parent.mkdir(parents=True, exist_ok=True)
            (out / name).write_text("plain\n", encoding="utf-8")
        line = "C:/" + users + "/Buildhost/src"
        allow = self.dir / "scripts/privacy-allowlist.json"
        allow.parent.mkdir()
        allow.write_text(json.dumps({"exceptions": [{"path": "a.txt", "rule": "user-path", "string_sha256": sha(line.encode())}]}), encoding="utf-8")
        own = mock.patch.object(privacy, "own_home_rule", return_value=("[\\\\/]+" + users + "[\\\\/]+Buildhost", [users]))
        args = {"output": str(out), "private_rules": None, "public_rules_only": True}
        previous = privacy.PRIVATE_RULES_FILE
        try:
            privacy.use_rules(None)
            with own, mock.patch.object(release, "REPO", self.dir):
                release.privacy_release(SimpleNamespace(**args, own_home=True))
                self.assertIs(release.load(out / "logs/privacy.json")["own_home"], True)
                privacy.use_rules(None)
                (out / "release/a.txt").write_text(line, encoding="utf-8")
                release.privacy_release(SimpleNamespace(**args))
                self.assertNotIn("own_home", release.load(out / "logs/privacy.json"))
                with self.assertRaisesRegex(ValueError, "Privacy failures"):
                    release.privacy_release(SimpleNamespace(**args, own_home=True))
                self.assertEqual([e["rule"] for e in release.load(out / "logs/privacy.json")["failures"]], [privacy.OWN_HOME])
                entry = {"path": "a.txt", "rule": privacy.OWN_HOME, "string_sha256": sha(line.encode())}
                known = json.loads(allow.read_text(encoding="utf-8"))["exceptions"]
                allow.write_text(json.dumps({"exceptions": [*known, entry]}), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "Privacy failures"):
                    release.privacy_release(SimpleNamespace(**args, own_home=True))
                allow.write_text(json.dumps({"exceptions": [*known, {**entry, "file_sha256": sha(line.encode())}]}), encoding="utf-8")
                release.privacy_release(SimpleNamespace(**args, own_home=True))
        finally:
            privacy.use_rules(previous)

    def test_a_home_folder_that_names_nobody_is_an_error(self):
        for home in ("relative/home", str(Path(self.dir.anchor) / "root"), str(Path(self.dir.anchor) / "home" / "\u00e5sa")):
            with self.assertRaises(ValueError):
                privacy.own_home_rule(home)


if __name__ == "__main__":
    unittest.main()
