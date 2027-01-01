"""Making a draft release out of packages that are already on GitHub. No network: gh is replaced."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

ROOT = Path(__file__).resolve().parents[2]
PUBREL = ROOT / "tools/pubrel"
sys.path[:0] = [str(PUBREL), str(ROOT / "scripts")]
import draft_release as draft
import release_records as records

VERSION, COMMIT, TOOLS = "1.2.3", "c" * 40, "d" * 40
WINDOWS = {name: name.encode() * 5 for name in records.release_files(VERSION, records.release_packages(VERSION))}
LINUX = {name: name.encode() * 3 for name in records.release_files(VERSION, [records.platform_package(VERSION, "linux-x64")])}
NOTES = "ModAVD 1.2.3\n\n- fixed\n"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def zipped(files):
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return raw.getvalue()


class GitHub:
    """The answers of gh for one release. `files` is what the record says, `artifact` what the run left."""

    def __init__(self, files, artifact):
        packages = records.release_packages(VERSION) * bool(set(files) & set(WINDOWS)) + [
            records.platform_package(VERSION, "linux-x64")] * bool(set(files) & set(LINUX))
        kind = {p["file"]: {"platform": p["platform"], "full": p["full"]} for p in packages}
        self.assets = {name: {"bytes": len(data), "sha256": sha(data), **kind.get(name, {})} for name, data in files.items()}
        self.assets["engine-source.tar.xz"] = {"bytes": 3, "sha256": "e" * 64}   # not published on its own
        self.sums = "".join(f"{sha(data)}  {name}\n" for name, data in sorted(files.items()))
        self.branch, self.compared = {"commit": {"sha": "a" * 40}, "protected": True}, "ahead"   # more was merged since
        self.older = []   # artifacts of earlier attempts: [(name, bytes)]
        self.releases, self.created, self.stored, self.after = [], [], {}, lambda releases: releases
        self.zips = {Path(name).stem: zipped({name: data}) for name, data in artifact.items()}
        self.zips[f"ModAVD-{VERSION}-records"] = zipped({"snapshot.json": b"{}"})
        self.run = {"id": 77, "run_attempt": 1, "run_started_at": "2027-01-01T10:00:00Z", "repository": {"full_name": "ModAVD/ModAVD"},
                    "head_repository": {"full_name": "ModAVD/ModAVD"}, "path": ".github/workflows/package-windows.yml",
                    "event": "workflow_dispatch", "head_branch": "main", "status": "completed", "conclusion": "success", "head_sha": TOOLS}

    def api(self, path):
        if path == "repos/ModAVD/ModAVD/branches/release%2F1.2":
            return self.branch
        if path == f"repos/ModAVD/ModAVD/compare/{COMMIT}...release/1.2?per_page=1":
            return {"status": self.compared}
        if path == "repos/ModAVD/ModAVD/actions/runs/77":
            return self.run
        if path.startswith("repos/ModAVD/ModAVD/actions/runs/77/artifacts"):
            return {"artifacts": [{"id": i, "name": name, "created_at": "2027-01-01T10:20:00Z", "expired": False,
                                   "digest": "sha256:" + sha(data)} for i, (name, data) in enumerate(self.zips.items())]
                    + [{"id": 100 + i, "name": name, "created_at": "2027-01-01T09:20:00Z", "expired": False, "digest": "sha256:" + sha(data)}
                       for i, (name, data) in enumerate(self.older)]}
        if path.startswith("repos/ModAVD/ModAVD/releases"):
            return self.releases
        raise AssertionError(path)

    def gh(self, *args, **_):
        if args[0] == "release":
            self.created.append(args)
            paths = [Path(a) for a in args[args.index("--notes-file") + 2:]]
            self.stored = {p.name: p.read_bytes() for p in paths}
            self.releases = [{"id": 9, "tag_name": f"v{VERSION}", "draft": True, "name": f"ModAVD {VERSION}", "prerelease": False,
                              "body": Path(args[args.index("--notes-file") + 1]).read_text(encoding="utf-8").replace("\n", "\r\n"),
                              "html_url": "https://github.com/ModAVD/ModAVD/releases/9",
                              "assets": [{"name": n, "size": len(d), "digest": "sha256:" + sha(d)} for n, d in self.stored.items()]}]
            self.releases = self.after(self.releases)
            return b""
        if "--paginate" in args:
            return "".join(json.dumps(r) + "\n" for r in self.releases).encode()
        record = args[-1].removeprefix(f"repos/ModAVD/ModAVD/contents/release/{VERSION}.").removesuffix(f"?ref={COMMIT}")
        return {"md": NOTES, "assets.json": json.dumps(self.assets), "SHA256SUMS.txt": self.sums}[record].encode()

    def download(self, artifact, target):
        target.write_bytes(self.older[artifact["id"] - 100][1] if artifact["id"] >= 100 else self.zips[artifact["name"]])


class Draft(unittest.TestCase):
    def draft(self, github, run="77", registered=None, version=VERSION, commit=COMMIT):
        registered = LINUX if registered is None else registered

        def platform_download(parts, root):
            self.assertEqual(set(parts["package"]["files"]), set(LINUX))
            (root / "package").mkdir(parents=True)
            for name, data in registered.items():
                (root / "package" / name).write_bytes(data)

        pins = {"schema": 1, "linux-x64": {"version": VERSION, "package": {
            "repo": "ModAVD/ModAVDPrebuilts", "tag": "package-linux-x64-v1.2.3", "files": {n: sha(d) for n, d in LINUX.items()}}}}
        out, err = io.StringIO(), io.StringIO()
        with tempfile.TemporaryDirectory() as work:
            table = Path(work) / "pins.json"
            table.write_text(json.dumps(pins), encoding="utf-8")
            argv = ["draft_release.py", "--version", version, "--commit", commit, "--run", run, "--folder", str(Path(work) / "release")]
            with (mock.patch.object(draft.ci, "api", github.api), mock.patch.object(draft, "gh", github.gh),
                  mock.patch.object(draft.ci, "download", github.download), mock.patch.object(draft.inputs, "download", platform_download),
                  mock.patch.object(draft.inputs, "PINS", table), mock.patch.object(sys, "argv", argv), mock.patch.object(draft.time, "sleep"),
                  contextlib.redirect_stdout(out), contextlib.redirect_stderr(err)):
                code = draft.main()
        return code, out.getvalue() + err.getvalue()

    def refused(self, github, message, **options):
        code, text = self.draft(github, **options)
        self.assertEqual((code, github.created), (1, []), text)
        self.assertRegex(text, message)

    def test_windows_packages_come_from_the_run(self):
        github = GitHub(WINDOWS, WINDOWS)
        code, text = self.draft(github)
        self.assertEqual(code, 0, text)
        self.assertEqual({n: d for n, d in github.stored.items() if n != "SHA256SUMS.txt"}, WINDOWS)
        self.assertEqual(github.stored["SHA256SUMS.txt"].decode(), github.sums.replace("\n", "\r\n"))
        args = github.created[0]
        self.assertEqual(args[:8], ("release", "create", "v1.2.3", "--repo", "ModAVD/ModAVD", "--draft", "--title", "ModAVD 1.2.3"))
        self.assertNotIn("--target", args)

    def test_what_is_there_after_making_the_draft_is_checked(self):
        def digest(value):
            def change(releases):
                releases[0]["assets"][0]["digest"] = value
                return releases
            return change

        for after, message in ((digest("sha256:" + "0" * 64), "not what was uploaded"), (digest(None), "has 1 releases"),
                               (lambda _: [], "has 0 releases"), (lambda releases: releases * 2, "has 2 releases")):
            github = GitHub(WINDOWS, WINDOWS)
            github.after = after
            code, text = self.draft(github)
            with self.subTest(message=message):
                self.assertEqual((code, len(github.created)), (1, 1), text)
                self.assertRegex(text, message)

    def test_version_and_commit_have_one_form(self):
        for change in (dict(version="1.2"), dict(version="v1.2.3"), dict(version="1.2.03"), dict(version="1.2.3\n"),
                       dict(commit="main"), dict(commit="C" * 40), dict(commit="c" * 39)):
            with self.subTest(change=change):
                self.refused(GitHub(WINDOWS, WINDOWS), "version is X.Y.Z", **change)

    def test_other_platforms_come_from_their_registered_release(self):
        github = GitHub({**WINDOWS, **LINUX}, WINDOWS)
        code, text = self.draft(github)
        self.assertEqual(code, 0, text)
        self.assertEqual({n: d for n, d in github.stored.items() if n != "SHA256SUMS.txt"}, {**WINDOWS, **LINUX})
        github = GitHub(LINUX, {})
        code, text = self.draft(github, run="")
        self.assertEqual(code, 0, text)
        self.assertEqual(set(github.stored), {*LINUX, "SHA256SUMS.txt"})

    def test_a_package_that_got_its_version_in_the_run_comes_from_the_run(self):
        """Whatever is registered by now: it can be the package for the next release."""
        package = next(iter(LINUX))
        github = GitHub({**WINDOWS, **LINUX}, {**WINDOWS, **LINUX})
        github.assets[package]["registered"] = {}
        code, text = self.draft(github, registered={n: b"the next one" for n in LINUX})
        self.assertEqual(code, 0, text)
        self.assertEqual({n: d for n, d in github.stored.items() if n != "SHA256SUMS.txt"}, {**WINDOWS, **LINUX})
        github = GitHub({**WINDOWS, **LINUX}, WINDOWS)
        github.assets[package]["registered"] = {}
        self.refused(github, f"has no {package} with the recorded SHA-256")

    def test_the_run_keeps_every_file_under_the_name_that_is_looked_for(self):
        """One artifact for each file, called like it without the extension"""
        workflow = (ROOT / ".github/workflows/package-windows.yml").read_text(encoding="utf-8").replace("${{ steps.pick.outputs.version }}", VERSION)
        kept = dict(re.findall(r"^ +name: (ModAVD-\S+)\n +path: \$\{\{ steps\.records\.outputs\.package \}\}/(\S+)$", workflow, re.M))
        packages = records.release_packages(VERSION) + [records.platform_package(VERSION, p) for p in records.EXTENSIONS if p != records.WINDOWS]
        self.assertEqual(kept, {Path(name).stem: name for name in records.release_files(VERSION, packages)})

    def test_only_the_history_of_the_protected_release_branch_counts(self):
        for protected, compared in ((True, "diverged"), (True, "behind"), (False, "ahead")):
            github = GitHub(WINDOWS, WINDOWS)
            github.branch["protected"], github.compared = protected, compared
            self.refused(github, "not in the history of the protected branch release/1.2")

    def test_a_run_that_was_run_again_still_has_the_first_files(self):
        github = GitHub(WINDOWS, {n: d + b"other" for n, d in WINDOWS.items()})
        github.older = [(Path(n).stem, zipped({n: d})) for n, d in WINDOWS.items()]
        for state in (dict(status="completed", conclusion="success"), dict(status="in_progress", conclusion=None), dict(status="completed", conclusion="failure")):
            github.run.update(run_attempt=2, **state)
            github.releases, github.created = [], []
            code, text = self.draft(github)
            self.assertEqual(code, 0, text)
            self.assertEqual({n: d for n, d in github.stored.items() if n != "SHA256SUMS.txt"}, WINDOWS)

    def test_an_existing_release_is_left_alone(self):
        for is_draft in (True, False):
            github = GitHub(WINDOWS, WINDOWS)
            github.releases = [{"id": 1, "tag_name": "v1.2.2", "draft": False}, {"id": 2, "tag_name": "v1.2.3", "draft": is_draft}]
            self.refused(github, r"already has a release \(2\)")

    def test_a_file_that_is_not_the_recorded_one(self):
        name = next(iter(WINDOWS))
        self.refused(GitHub(WINDOWS, {**WINDOWS, name: b"x" * len(WINDOWS[name])}), "has no .* with the recorded SHA-256 .*; it has " + sha(b"x" * len(WINDOWS[name])))
        self.refused(GitHub(WINDOWS, {**WINDOWS, name: WINDOWS[name] + b"x"}), "with the recorded SHA-256")
        self.refused(GitHub(WINDOWS, {n: d for n, d in WINDOWS.items() if n != name}), "it has none that has not expired")
        github = GitHub(WINDOWS, WINDOWS)
        github.assets[name]["bytes"] += 1
        self.refused(github, "not the file that the release PR recorded")
        github = GitHub(WINDOWS, WINDOWS)
        github.zips[Path(name).stem] = zipped({name: WINDOWS[name], "more": b"x"})
        self.refused(github, "must hold " + name + " alone")
        name = next(iter(LINUX))
        self.refused(GitHub({**WINDOWS, **LINUX}, WINDOWS), "not the file that the release PR recorded", registered={**LINUX, name: b"y"})

    def test_records_that_disagree(self):
        name = next(iter(WINDOWS))
        github = GitHub(WINDOWS, WINDOWS)
        github.assets[name]["sha256"] = "0" * 64
        self.refused(github, "differ for")
        github = GitHub(WINDOWS, WINDOWS)
        github.sums += "0" * 64 + "  extra.zip\n"
        self.refused(github, "lists .*extra.zip")
        github = GitHub(WINDOWS, WINDOWS)
        github.sums = "".join(github.sums.splitlines(True)[1:])
        self.refused(github, "expected")

    def test_the_run_must_be_a_finished_packaging_run(self):
        github = GitHub(WINDOWS, WINDOWS)
        github.run["path"] = ".github/workflows/check.yml"
        self.refused(github, "^ERROR: Run 77: path")
        for run in ("", "0", "77 --x", "../77"):
            self.refused(GitHub(WINDOWS, WINDOWS), "need the number", run=run)

    def test_what_github_stored_is_compared(self):
        wanted = {"a.zip": (3, "1" * 64)}
        good = {"draft": True, "tag_name": f"v{VERSION}", "prerelease": False, "name": "ModAVD 1.2.3", "body": "x\r\ny \r\n", "html_url": "u",
                "assets": [{"name": "a.zip", "size": 3, "digest": "sha256:" + "1" * 64}]}
        draft.check_draft(good, VERSION, "x\ny\n", wanted)
        for change in ({"draft": False}, {"draft": None}, {"tag_name": "v9.9.9"}, {"prerelease": True}, {"name": "other"}, {"body": "z"}, {"assets": []},
                       {"assets": [{**good["assets"][0], "digest": None}]}, {"assets": [{**good["assets"][0], "size": 4}]},
                       {"assets": good["assets"] + [{**good["assets"][0], "name": "b.zip"}]}):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "not what was uploaded"):
                draft.check_draft({**good, **change}, VERSION, "x\ny\n", wanted)
        self.assertEqual(draft.differences({**good, "draft": False, "body": None, "name": "x"}, VERSION, "x\ny\n", wanted), ["name", "notes"])


if __name__ == "__main__":
    unittest.main()