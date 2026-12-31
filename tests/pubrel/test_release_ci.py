"""Tests of release_ci.py (the release workflows' checks) against a fake GitHub; no network.

    python -I tests/pubrel/test_release_ci.py
"""
import hashlib
import io
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
import warnings
import zipfile
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
PUBREL = ROOT / "tools/pubrel"
sys.path.insert(0, str(PUBREL))
import release_ci as ci  # noqa: E402
import release_records  # noqa: E402

REPO = "ModAVD/ModAVD"
MGR = "ModAVD/ModAVDManager"
E2E = "ModAVD/ModAVDE2E"
VER = "0.42.0"
TAG = "v0.42.0"
URL = f"https://github.com/{REPO}/releases/tag/{TAG}"
BRANCH = "release/0.42"


def packed_records(entries):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, value in entries:
            archive.writestr(name, value)
    return buf.getvalue()


def h(name):
    return hashlib.sha1(name.encode()).hexdigest()


class FakeGitHub:
    """Same methods as release_ci.Api, on in-memory data. Commits are global names -> sha; parents give ancestry."""

    def __init__(self):
        self.parents = {}      # sha -> [parent shas]
        self.trees = {}        # sha -> tree
        self.titles = {}       # sha -> first line
        self.refs = {}         # (repo, "heads/x" | "tags/x") -> sha
        self.pulls = {}        # (repo, n) -> dict
        self.pull_commit_list = {}   # (repo, n) -> [sha]
        self.commit_pull_list = {}   # sha -> [pull dicts]
        self.issues = {}       # n -> {"state", "title", "labels"}
        self.comments = {}     # n -> [bodies]
        self.files = {}        # (repo, path, sha) -> bytes
        self.releases = {}     # (repo, tag) -> dict
        self.calls = []        # mutations, in order
        self.fail = set()      # (op, n) that raise

    # -- building
    def commit(self, repo, name, parents=(), tree=None, title=None):
        sha = h(name)
        self.parents[sha] = [h(p) for p in parents]
        self.trees[sha] = tree or h("tree " + name)
        self.titles[sha] = title or name
        return sha

    def ancestors(self, sha):
        seen, todo = set(), [sha]
        while todo:
            s = todo.pop()
            if s not in seen:
                seen.add(s)
                todo += self.parents.get(s, [])
        return seen

    def resolve(self, repo, ref):
        if ref in self.parents:
            return ref
        return self.refs.get((repo, f"heads/{ref}")) or self.refs.get((repo, f"tags/{ref}")) or ref

    # -- Api
    def ref_commit(self, repo, ref):
        return self.refs.get((repo, ref), "")

    def pull(self, repo, number):
        if (repo, number) not in self.pulls:
            raise ci.NotFound(f"{repo}#{number}")
        return self.pulls[(repo, number)]

    def compare_status(self, repo, base, head):
        b, hd = self.resolve(repo, base), self.resolve(repo, head)
        if b == hd:
            return "identical"
        if b in self.ancestors(hd):
            return "ahead"
        if hd in self.ancestors(b):
            return "behind"
        return "diverged"

    def commit_tree(self, repo, sha):
        return self.trees[sha]

    def commit_sha(self, repo, ref):
        full = [s for s in self.parents if s.startswith(ref)]
        if len(full) != 1:
            raise ci.NotFound(ref)
        return full[0]

    def main_commits_since(self, repo, since):
        main = self.refs.get((repo, "heads/main"))
        return [(s, self.titles[s]) for s in self.ancestors(main)] if main else []

    def issue(self, repo, number):
        i = self.issues[number]
        return {"state": i["state"], "title": i["title"], "labels": list(i["labels"])}

    def issue_comments(self, repo, number):
        return list(self.comments.get(number, []))

    def file_bytes(self, repo, path, ref):
        return self.files.get((repo, path, ref))

    def release_by_tag(self, repo, tag):
        return self.releases.get((repo, tag))

    def commit_pulls(self, repo, sha):
        return self.commit_pull_list.get(sha, [])

    def pull_commits(self, repo, number):
        return self.pull_commit_list.get((repo, number), [])

    def _mutate(self, op, number):
        self.calls.append((op, number))
        if (op, number) in self.fail:
            raise RuntimeError(f"HTTP 502 on {op} #{number}")

    def comment(self, repo, number, body):
        self._mutate("comment", number)
        self.comments.setdefault(number, []).append(body)

    def close_issue(self, repo, number):
        self._mutate("close", number)
        self.issues[number]["state"] = "closed"

    def remove_label(self, repo, number, label):
        self._mutate("unlabel", number)
        assert label == ci.PENDING
        if label in self.issues[number]["labels"]:
            self.issues[number]["labels"].remove(label)


def entry(issue, prs, kind="close", note=""):
    return {"issue": issue, "prs": prs, "kind": kind, "note": note}


def merged(number, sha, base="main"):
    return {"number": number, "state": "closed", "merged_at": "2026-11-10T10:00:00Z", "merge_commit_sha": sha, "base": {"ref": base}, "body": ""}


class Scenario:
    """ModAVD main: m0 - p180 - p93 - m1 - p181 (merged after the freeze); release/0.42 = m1 - rel (tagged v0.42.0).
    ModAVDManager: g0 - p130 - gtag (v0.42.0) - p131. #93's recorded merge commit was rewritten off main (11-04)."""

    def __init__(self):
        g = self.gh = FakeGitHub()
        g.commit(REPO, "m0")
        self.p180 = g.commit(REPO, "p180", ["m0"], title="fix a (#180)")
        self.old93 = g.commit(REPO, "old93", ["m0"], tree=h("tree93"), title="乱码 (#93)")
        self.p93 = g.commit(REPO, "p93", ["p180"], tree=h("tree93"), title="fix b (#93)")
        self.m1 = g.commit(REPO, "m1", ["p93"])
        self.p181 = g.commit(REPO, "p181", ["m1"], title="fix c (#181)")
        self.test182 = g.commit(REPO, "test182", ["m0"])
        self.rel = g.commit(REPO, "rel", ["m1"])
        g.refs[(REPO, "heads/main")] = self.p181
        g.refs[(REPO, f"heads/{BRANCH}")] = self.rel
        g.refs[(REPO, f"tags/{TAG}")] = self.rel
        g.commit(MGR, "g0")
        self.p130 = g.commit(MGR, "p130", ["g0"])
        self.gtag = g.commit(MGR, "gtag", ["p130"])
        self.p131 = g.commit(MGR, "p131", ["gtag"])
        g.refs[(MGR, "heads/main")] = self.p131
        g.refs[(MGR, f"tags/{TAG}")] = self.gtag
        self.e40 = g.commit(E2E, "e40")
        g.refs[(E2E, "heads/main")] = self.e40
        g.pulls[(REPO, 180)] = merged(180, self.p180)
        g.pulls[(REPO, 181)] = merged(181, self.p181)
        g.pulls[(REPO, 93)] = merged(93, self.old93)
        # an open PR: GitHub still fills merge_commit_sha with its test merge
        g.pulls[(REPO, 182)] = {"number": 182, "state": "open", "merged_at": None, "merge_commit_sha": self.p180, "base": {"ref": "main"}}
        g.pulls[(MGR, 130)] = merged(130, self.p130)
        g.pulls[(MGR, 131)] = merged(131, self.p131)
        g.pulls[(E2E, 40)] = merged(40, self.e40)
        g.releases[(REPO, TAG)] = {"tag_name": TAG, "draft": False}
        self.entries = [
            entry(201, ["ModAVDManager#130"]),
            entry(202, ["ModAVD#180"], "keep", "Partly fixed in this release."),
            entry(203, ["ModAVDE2E#40"]),
            entry(204, ["ModAVD#181"]),
            entry(205, ["ModAVDManager#131"]),
            entry(206, [], "close", "qemu 补丁 0007 修的"),
            entry(207, ["ModAVD#182"]),
            entry(208, ["ModAVD#180"], "comment"),
            entry(209, ["ModAVD#180"]),
            entry(210, ["ModAVD#93"]),
            entry(211, ["ModAVDFoo#1"]),
            entry(212, [f"ModAVD@{self.p180[:12]}"]),
            entry(213, ["ModAVD#180", "ModAVD#181"]),
            entry(214, ["ModAVD#180"], "comment"),
        ]
        for n in range(201, 215):
            g.issues[n] = {"state": "open", "title": f"Issue {n}", "labels": [ci.PENDING]}
        g.issues[203]["state"] = "closed"
        g.issues[214]["state"] = "closed"
        g.issues[206]["labels"] = []      # nobody put the label on it
        g.issues[209]["state"] = "closed"
        g.comments[209] = [f"随 ModAVD {TAG} 发布：{URL}"]   # done last time, only the label is left
        self.write()

    def write(self, data=None):
        data = data if data is not None else {"version": VER, "manager": VER, "issues": self.entries}
        self.gh.files[(REPO, f"release/{VER}.issues.json", self.rel)] = ci.dump_issues(data).encode("utf-8")

    def run(self, dry_run=False):
        return ci.close_issues(self.gh, REPO, TAG, dry_run)


class CloseIssues(unittest.TestCase):
    CLOSED = [201, 206, 210, 212]            # kind close, every fix in this release
    COMMENTED = [202, 203, 214]              # keep (left open), already closed
    SKIPPED = [204, 205, 207, 208, 211, 213]

    def test_first_run(self):
        s = Scenario()
        code, lines = s.run()
        self.assertEqual(code, 0, "\n".join(lines))
        g = s.gh
        want = []
        for n in sorted(self.CLOSED + self.COMMENTED + [209]):
            if n in self.CLOSED:
                want += [("comment", n), ("close", n)]
            elif n in self.COMMENTED:
                want += [("comment", n)]
            if n != 206:
                want += [("unlabel", n)]
        self.assertEqual(g.calls, want)
        for n in self.CLOSED + [203, 209, 214]:
            self.assertEqual(g.issues[n]["state"], "closed", n)
        self.assertEqual(g.issues[202]["state"], "open")
        for n in self.SKIPPED:
            self.assertEqual(g.issues[n], {"state": "open", "title": f"Issue {n}", "labels": [ci.PENDING]}, n)
            self.assertNotIn(n, g.comments)
        self.assertEqual(g.comments[201], [f"随 ModAVD {TAG} 发布：{URL}"])
        self.assertEqual(g.comments[206], [f"随 ModAVD {TAG} 发布：{URL}\n\nqemu 补丁 0007 修的"])
        self.assertEqual(g.comments[202], [f"Partly fixed in this release.\n\n发布页：{URL}"])
        # kind close on an issue someone already closed: the same text as a close (as the local script did)
        self.assertEqual(g.comments[203], [f"随 ModAVD {TAG} 发布：{URL}"])
        self.assertEqual(g.comments[214], [f"已随 ModAVD {TAG} 发布：{URL}"])
        self.assertEqual(g.comments[209], [f"随 ModAVD {TAG} 发布：{URL}"])
        text = "\n".join(lines)
        for n, why in [(204, "ModAVD#181 的合并提交"), (205, "不在 v0.42.0 里"), (207, "ModAVD#182 还没合"),
                       (208, "还开着"), (211, "不认识的仓库 ModAVDFoo"), (213, "ModAVD#181 的合并提交")]:
            row = [line for line in text.split("\n") if line.startswith(f"| #{n} ")]
            self.assertTrue(row and why in row[-1] and "跳过" in row[-1], f"#{n}: {row}")
        self.assertIn("跳过 6 个", text)
        self.assertIn("改按 main 上的 squash 提交", text)

    def test_hold_keeps_label_and_posts_nothing(self):
        # the fix is still in incoming/ (not rebuilt this release): no comment, no close, the label stays for the next one
        s = Scenario()
        s.entries.append(entry(215, [], "hold", "修复所需的补丁还留在 incoming/windows-keymap-sequence-drag"))
        s.gh.issues[215] = {"state": "open", "title": "Issue 215", "labels": [ci.PENDING]}
        s.write()
        code, lines = s.run()
        self.assertEqual(code, 0, "\n".join(lines))
        self.assertFalse([c for c in s.gh.calls if c[1] == 215], s.gh.calls)
        self.assertEqual(s.gh.issues[215], {"state": "open", "title": "Issue 215", "labels": [ci.PENDING]})
        self.assertNotIn(215, s.gh.comments)
        row = [line for line in "\n".join(lines).split("\n") if line.startswith("| #215 ")]
        self.assertTrue(row and "留到下一版" in row[-1] and "跳过" in row[-1], row)

    def test_run_again_changes_nothing(self):
        s = Scenario()
        self.assertEqual(s.run()[0], 0)
        before = json.dumps([s.gh.issues, s.gh.comments], sort_keys=True)
        s.gh.calls.clear()
        code, lines = s.run()
        self.assertEqual(code, 0, "\n".join(lines))
        self.assertEqual(s.gh.calls, [])
        self.assertEqual(json.dumps([s.gh.issues, s.gh.comments], sort_keys=True), before)

    def test_failed_issue_keeps_label_and_run_again_finishes(self):
        s = Scenario()
        s.gh.fail = {("comment", 201), ("close", 210)}
        code, lines = s.run()
        self.assertEqual(code, 1)
        self.assertIn("还没做完：#201、#210", "\n".join(lines))
        self.assertEqual(s.gh.issues[201], {"state": "open", "title": "Issue 201", "labels": [ci.PENDING]})
        # 210's comment went out, its close did not: the label stays, and the run again does not comment twice
        self.assertEqual(s.gh.issues[210]["labels"], [ci.PENDING])
        self.assertEqual(len(s.gh.comments[210]), 1)
        self.assertEqual(s.gh.issues[212]["state"], "closed")   # the others went on
        s.gh.fail = set()
        s.gh.calls.clear()
        code, lines = s.run()
        self.assertEqual(code, 0, "\n".join(lines))
        self.assertEqual(s.gh.calls, [("comment", 201), ("close", 201), ("unlabel", 201), ("close", 210), ("unlabel", 210)])
        self.assertEqual(len(s.gh.comments[210]), 1)

    def test_dry_run_changes_nothing(self):
        s = Scenario()
        code, lines = s.run(dry_run=True)
        self.assertEqual((code, s.gh.calls), (0, []))
        self.assertIn("| #201 Issue 201 | ModAVDManager#130 | 关掉，附发布链接，去掉 0-pending-release |", "\n".join(lines))

    def test_release_must_be_published(self):
        for release in [None, {"tag_name": TAG, "draft": True}]:
            s = Scenario()
            if release is None:
                del s.gh.releases[(REPO, TAG)]
            else:
                s.gh.releases[(REPO, TAG)] = release
            code, lines = s.run()
            self.assertEqual((code, s.gh.calls), (1, []))
            self.assertIn("还没发布", lines[0])

    def test_tag_and_issues_file_required(self):
        s = Scenario()
        self.assertEqual(ci.close_issues(s.gh, REPO, "v37.2.10-mas32")[0], 1)
        del s.gh.files[(REPO, f"release/{VER}.issues.json", s.rel)]
        code, lines = s.run()
        self.assertEqual((code, s.gh.calls), (1, []))
        self.assertIn("没有 release/0.42.0.issues.json", lines[0])
        s.write({"version": "0.41.1", "manager": VER, "issues": []})
        code, lines = s.run()
        self.assertEqual((code, s.gh.calls), (1, []))
        self.assertIn("not 0.42.0", lines[0])

    def test_attached_issue_and_component_records(self):
        s = Scenario()
        selection = json.loads((PUBREL / "fixtures/components.resolved.fixture.json").read_text(encoding="utf-8"))
        selection["version"] = VER
        selection["components"]["manager"].update(tag=TAG, commit=s.gtag)
        records = {f"{VER}.components.json": json.dumps(selection).encode(),
                   f"{VER}.issues.json": ci.dump_issues({
                       "version": VER, "manager": VER, "issues": [entry(201, ["ModAVDManager#130"])],
                       "components": {k: v["tag"] for k, v in selection["components"].items()}}).encode()}
        for compact in (False, True):
            with self.subTest(compact=compact):
                s = Scenario()
                files = records.copy()
                if compact:
                    members = {f"{VER}.{suffix}": b"{}" for suffix in ci.REQUIRED}
                    members.update(records)
                    archive = ci.archive_name(VER)
                    files = {archive: packed_records(members.items()), f"{VER}.issues.json": b"bad flat backup"}
                s.gh.releases[REPO, TAG]["assets"] = [{"name": n} for n in files]
                fetch = s.gh.asset_bytes = mock.Mock(side_effect=lambda repo, asset: files[asset["name"]])
                code, lines = s.run()
                self.assertEqual(code, 0, lines)
                self.assertEqual(s.gh.calls, [("comment", 201), ("close", 201), ("unlabel", 201)])
                if compact:
                    fetch.assert_called_once_with(REPO, {"name": archive})
                    del members[f"{VER}.issues.json"]
                    files[archive] = packed_records(members.items())
                    s.gh.calls.clear()
                    code, lines = s.run()
                    self.assertEqual((code, s.gh.calls), (1, []), lines)
                    self.assertIn(f"{VER}.issues.json", lines[0])

    def test_issues_file_from_the_tagged_commit(self):
        """A different issues.json at the release branch head (after the release) is not read."""
        s = Scenario()
        later = s.gh.commit(REPO, "later", ["rel"])
        s.gh.refs[(REPO, f"heads/{BRANCH}")] = later
        s.gh.files[(REPO, f"release/{VER}.issues.json", later)] = ci.dump_issues({"version": VER, "manager": VER, "issues": [entry(204, ["ModAVD#181"])]}).encode()
        s.entries = [entry(201, ["ModAVDManager#130"])]
        s.write()
        self.assertEqual(s.run()[0], 0)
        self.assertEqual(s.gh.calls, [("comment", 201), ("close", 201), ("unlabel", 201)])

    def test_manager_without_tag_skips_its_prs(self):
        s = Scenario()
        del s.gh.refs[(MGR, f"tags/{TAG}")]
        code, lines = s.run()
        self.assertEqual(code, 0)
        self.assertNotIn(("close", 201), s.gh.calls)
        self.assertIn("ModAVD/ModAVDManager 还没有 v0.42.0", "\n".join(lines))

    def test_rewritten_merge_commit_needs_exactly_one_match(self):
        s = Scenario()
        s.gh.commit(REPO, "p93b", ["p93"], tree=h("tree93"), title="again (#93)")
        s.gh.parents[s.m1] = [h("p93b")]
        s.entries = [entry(210, ["ModAVD#93"])]
        s.write()
        code, lines = s.run()
        self.assertEqual((code, s.gh.calls), (0, []))
        self.assertIn("main 上有 2 个标题和树都对得上的提交", "\n".join(lines))
        s = Scenario()
        s.gh.trees[s.p93] = h("other tree")
        s.entries = [entry(210, ["ModAVD#93"])]
        s.write()
        code, lines = s.run()
        self.assertEqual((code, s.gh.calls), (0, []))
        self.assertIn("树不同", "\n".join(lines))

    def test_a_fix_merged_into_the_release_branch(self):
        """The issues are closed when the release is published, before the release branch is merged back into main."""
        s = Scenario()
        fix, later = s.gh.commit(REPO, "fix", ["m1"]), s.gh.commit(REPO, "later", ["rel"])
        s.gh.parents[s.rel] = [fix]
        s.gh.pulls[(REPO, 300)], s.gh.pulls[(REPO, 301)] = merged(300, fix, BRANCH), merged(301, later, BRANCH)
        s.entries = [entry(201, ["ModAVD#300"]), entry(210, ["ModAVD#301"])]   # the second one came after the release
        s.write()
        code, lines = s.run()
        self.assertEqual(code, 0)
        self.assertEqual([n for op, n in s.gh.calls if op == "close"], [201])
        self.assertIn("不在 main 上", "\n".join(lines))

    def test_close_after_comment_only_closes(self):
        s = Scenario()
        s.gh.comments[201] = [f"随 ModAVD {TAG} 发布：{URL}"]
        s.entries = [entry(201, ["ModAVDManager#130"])]
        s.write()
        self.assertEqual(s.run()[0], 0)
        self.assertEqual(s.gh.calls, [("close", 201), ("unlabel", 201)])


class IssuesFile(unittest.TestCase):
    def good(self):
        return {"version": VER, "manager": "0.41.1", "issues": [entry(1, ["ModAVD#2", "ModAVDManager@abcdef1"]), entry(3, [], "keep", "x")]}

    def test_accepts_and_round_trips(self):
        data = self.good()
        self.assertEqual(ci.load_issues(json.loads(ci.dump_issues(data)), VER), data)
        self.assertTrue(ci.dump_issues(data).endswith("]\n}\n"))

    def test_refuses(self):
        cases = [
            (lambda d: d.update(version="0.42"), "version"),
            (lambda d: d.update(manager="v0.41.1"), "manager"),
            (lambda d: d.update(extra=1), "exactly"),
            (lambda d: d["issues"][0].update(kind="fix"), "kind"),
            (lambda d: d["issues"][0].update(issue="1"), "positive"),
            (lambda d: d["issues"][0].update(issue=True), "positive"),
            (lambda d: d["issues"][0].update(prs=["#2"]), "prs"),
            (lambda d: d["issues"][0].update(prs=["ModAVD#2 "]), "prs"),
            (lambda d: d["issues"][0].update(prs=["ModAVD#2", "ModAVD#2"]), "twice"),
            (lambda d: d["issues"][1].update(kind="close", note=" "), "source patch"),
            (lambda d: d["issues"][1].update(prs=["ModAVD#5"], note=""), "keep"),
            (lambda d: d["issues"].append(entry(1, ["ModAVD#9"])), "twice"),
            (lambda d: d["issues"][0].pop("note"), "exactly"),
        ]
        for change, message in cases:
            data = self.good()
            change(data)
            with self.assertRaisesRegex(ValueError, message):
                ci.load_issues(data)
        with self.assertRaisesRegex(ValueError, "not 0.42.1"):
            ci.load_issues(self.good(), "0.42.1")

    def test_command_writes_canonical_file(self):
        with tempfile.TemporaryDirectory() as d:
            src, out = Path(d) / "in.json", Path(d) / "release" / f"{VER}.issues.json"
            src.write_text(json.dumps([entry(7, ["ModAVD#8"], "close", "说明")]), encoding="utf-8")
            with mock.patch("sys.stdout", io.StringIO()):
                self.assertEqual(ci.main(["issues-json", "--version", VER, "--manager", VER, "--input", str(src), "--output", str(out)]), 0)
            self.assertEqual(out.read_bytes(), ci.dump_issues({"version": VER, "manager": VER, "issues": [entry(7, ["ModAVD#8"], "close", "说明")]}).encode())
            self.assertNotIn(b"\r", out.read_bytes())
            src.write_text(json.dumps([entry(7, ["nope"])]), encoding="utf-8")
            with mock.patch("sys.stderr", io.StringIO()):
                self.assertEqual(ci.main(["issues-json", "--version", VER, "--manager", VER, "--input", str(src), "--output", str(out) + "2"]), 1)
            self.assertFalse(Path(str(out) + "2").exists())


class ComponentIssues(unittest.TestCase):
    """ModAVD#341: fixes in ModAVDExtras, ModAVDHostIME, ModAVDKernelSU count when they are in that component's tag
    of this release (issues.json components); a component kept at an older tag leaves them for later."""

    def scenario(self, components):
        s = Scenario()
        g = s.gh
        for name in ("ModAVDExtras", "ModAVDHostIME", "ModAVDKernelSU"):
            repo = f"{ci.OWNER}/{name}"
            g.commit(repo, name + "0")
            fix = g.commit(repo, name + "fix", [name + "0"])
            later = g.commit(repo, name + "later", [name + "fix"])
            g.refs[(repo, "heads/main")] = later
            g.refs[(repo, "tags/v0.41.0")] = h(name + "0")     # the previous release: before the fix
            g.refs[(repo, f"tags/{TAG}")] = fix                  # this release: has the fix
            g.pulls[(repo, 5)] = merged(5, fix)
            g.pulls[(repo, 6)] = merged(6, later)
        s.entries = [entry(301, ["ModAVDExtras#5"]), entry(302, ["ModAVDHostIME#5"]), entry(303, ["ModAVDKernelSU#5"]),
                     entry(304, ["ModAVDKernelSU#6"])]
        for n in range(301, 305):
            g.issues[n] = {"state": "open", "title": f"Issue {n}", "labels": [ci.PENDING]}
        data = {"version": VER, "manager": VER, "issues": s.entries}
        if components is not None:
            data["components"] = components
        s.write(data)
        return s

    def actions(self, s):
        code, lines = s.run(dry_run=True)
        self.assertEqual(code, 0, "\n".join(lines))
        return {n: next(line for line in lines if line.startswith(f"| #{n} ")) for n in range(301, 305)}

    def test_fix_in_the_component_tag_of_this_release(self):
        rows = self.actions(self.scenario({"extras": VER, "ime": VER, "kernelsu": VER}))
        for n in (301, 302, 303):
            self.assertIn("关掉", rows[n])
        self.assertIn("跳过", rows[304])
        self.assertIn(f"不在 {TAG} 里", rows[304])

    def test_component_kept_at_an_older_tag(self):
        rows = self.actions(self.scenario({"extras": "0.41.0", "ime": VER, "kernelsu": "0.41.0"}))
        self.assertIn("不在 v0.41.0 里", rows[301])
        self.assertIn("关掉", rows[302])
        self.assertIn("不在 v0.41.0 里", rows[303])

    def test_without_components_a_component_fix_is_not_taken(self):
        rows = self.actions(self.scenario(None))
        for n in (301, 302, 303):
            self.assertIn("components 没写", rows[n])

    def test_tag_not_made_yet(self):
        rows = self.actions(self.scenario({"extras": "0.42.9", "ime": VER, "kernelsu": VER}))
        self.assertIn("还没有 v0.42.9", rows[301])

    def test_issues_file_components(self):
        data = {"version": VER, "manager": VER, "components": {"extras": VER, "kernelsu": "3.3.1-a14-6.1"}, "issues": []}
        self.assertEqual(ci.load_issues(json.loads(ci.dump_issues(data))), data)
        for bad in ({"manager": VER}, {"extras": "v0.42.0"}, {"ime": 1}, []):
            with self.assertRaisesRegex(ValueError, "components"):
                ci.load_issues({"version": VER, "manager": VER, "components": bad, "issues": []})
        with tempfile.TemporaryDirectory() as d:
            src, out = Path(d) / "in.json", Path(d) / "out.json"
            src.write_text("[]", encoding="utf-8")
            with mock.patch("sys.stdout", io.StringIO()):
                self.assertEqual(ci.main(["issues-json", "--version", VER, "--manager", VER, "--components", '{"ime": "1.0.0"}',
                                          "--input", str(src), "--output", str(out)]), 0)
            self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["components"], {"ime": "1.0.0"})


class ReviewedHead(unittest.TestCase):
    A, B = "a" * 40, "b" * 40

    def test_append_and_replace(self):
        self.assertEqual(ci.set_reviewed_head("发版 0.42.0。\n\nRefs ModAVD/ModAVD#1\n", self.A), f"发版 0.42.0。\n\nRefs ModAVD/ModAVD#1\n\nReviewed-Head: {self.A}\n")
        body = f"x\r\nReviewed-Head: {self.A}\r\ny\r\nReviewed-Head: {self.B}\r\n"
        self.assertEqual(ci.set_reviewed_head(body, self.B), f"x\nReviewed-Head: {self.B}\ny\n")
        self.assertEqual(ci.reviewed_heads(ci.set_reviewed_head("", self.A)), [self.A])
        with self.assertRaises(ValueError):
            ci.set_reviewed_head("x", "A" * 40)


class VerifyScenario:
    def __init__(self, target="sha", version=VER):
        self.version = version
        branch = f"release/{version.rsplit('.', 1)[0]}"
        g = self.gh = FakeGitHub()
        g.commit(REPO, "m0")
        self.head = g.commit(REPO, "prhead", ["m0"], tree=h("reltree"))
        self.rel = g.commit(REPO, "rel", ["m0"], tree=h("reltree"))
        g.refs[(REPO, f"heads/{branch}")] = self.rel
        self.main_bytes, self.src_bytes = b"main zip bytes", b"source zip bytes"
        self.main, self.src = f"ModAVD-{version}-win-x64.zip", f"ModAVD-{version}-sources.zip"
        zips = {self.main: self.main_bytes, self.src: self.src_bytes}
        # one package up to 0.59.0 and no list of them; two packages, listed in assets.json, after that
        packages = release_records.release_packages(version) if ci.VERSION_RE.fullmatch(version) and tuple(
            map(int, version.split("."))) > release_records.LAST_SINGLE_PACKAGE else []
        self.full = packages[1]["file"] if packages else None
        if self.full:
            zips[self.full] = b"full zip bytes"
        self.assets = {n: {"bytes": len(b), "sha256": hashlib.sha256(b).hexdigest(),
                           **next(({"platform": p["platform"], "full": p["full"]} for p in packages if p["file"] == n), {})}
                       for n, b in zips.items()}
        self.sums = "".join(f"{hashlib.sha256(b).hexdigest()}  {n}\n" for n, b in sorted(zips.items())).encode()
        self.notes = f"# ModAVD {version}\n\n公告\n\n<!-- modavd:github-only -->\n\n哈希\n"
        g.files[(REPO, f"release/{version}.SHA256SUMS.txt", self.rel)] = self.sums
        g.files[(REPO, f"release/{version}.md", self.rel)] = self.notes.encode()
        g.files[(REPO, f"release/{version}.assets.json", self.rel)] = json.dumps(self.assets).encode()
        pr = {"number": 250, "merged_at": "2026-11-17T10:00:00Z", "merge_commit_sha": self.rel, "base": {"ref": branch},
              "body": f"发版 ModAVD {version}。\r\n\r\nReviewed-Head: {self.head}\r\n\r\nRefs ModAVD/ModAVD#1\r\n"}
        g.pulls[(REPO, 250)] = pr
        g.commit_pull_list[self.rel] = [pr]
        g.pull_commit_list[(REPO, 250)] = [h("prfirst"), self.head]
        # the asset is the packaging output's CRLF copy of the committed LF file
        self.files = {self.main: self.main_bytes, self.src: self.src_bytes, "SHA256SUMS.txt": self.sums.replace(b"\n", b"\r\n")}
        if self.full:
            self.files[self.full] = zips[self.full]
        self.release = {"tag_name": f"v{version}", "name": f"ModAVD {version}", "draft": True, "html_url": "https://example.invalid/r",
                        "target_commitish": self.rel if target == "sha" else branch, "body": self.notes.replace("\n", "\r\n") + "\r\n",
                        "assets": [{"name": n, "size": len(b), "digest": f"sha256:{hashlib.sha256(b).hexdigest()}"} for n, b in self.files.items()]}

    def downloaded(self):
        return "".join(f"{hashlib.sha256(b).hexdigest()}  {n}\n" for n, b in self.files.items())

    def run(self):
        return ci.verify_release(self.gh, REPO, self.version, self.release, self.downloaded(), self.files.get("SHA256SUMS.txt"))


class VerifyRelease(unittest.TestCase):
    def attachment_fixture(self):
        s = VerifyScenario(version="1.0.1")
        s.gh.files.clear()
        s.gh.commit_pull_list.clear()
        selection = json.loads((PUBREL / "fixtures/components.resolved.fixture.json").read_text(encoding="utf-8"))
        selection["version"] = s.version
        selection["components"]["manager"]["tag"] = "v1.0.1"
        tags = {k: v["tag"] for k, v in selection["components"].items()}
        records = {"1.0.1." + n: b"{}" for n in ("changelog.json", "changelog-held.json", "sources.SHA256SUMS.txt")}
        records["1.0.1.assets.json"] = json.dumps(s.assets).encode()
        records.update({"1.0.1.components.json": json.dumps(selection).encode(),
                        "1.0.1.issues.json": ci.dump_issues(dict(version=s.version, manager=s.version, components=tags, issues=[])).encode(),
                        "1.0.1.md": s.notes.encode(), "1.0.1.SHA256SUMS.txt": s.sums})
        return s, records

    def test_attachment_draft_without_pr(self):
        s, records = self.attachment_fixture()
        s.files.update(records)
        s.release["assets"].extend({"name": n, "digest": "sha256:" + hashlib.sha256(b).hexdigest()} for n, b in records.items())
        with (mock.patch.object(ci.subprocess, "check_output", return_value="v1.0.0\n"),
              mock.patch.object(ci.subprocess, "run") as diff):
            diff.return_value.returncode = 0
            args = (s.gh, REPO, s.version, s.release, s.downloaded(), s.files["SHA256SUMS.txt"], records)
            self.assertEqual(ci.verify_release(*args)[0], [])
            diff.return_value.returncode = 1
            self.assertIn("进包内容", ci.verify_release(*args)[0][0])


    def test_compact_draft_through_verify_command(self):
        cases = {"ok": "", "without archive": "缺少下载", "missing runtime": "附件应该正好是",
                 "stray flat": "不能和散件记录混用", "inner sums": "不一样", "missing member": "1.0.1.assets.json",
                 "missing digest": "GitHub 摘要", "wrong digest": "GitHub 摘要", "wrong local hash": "下载下来是",
                 "optional source record": ""}
        for case, error in cases.items():
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                s, records = self.attachment_fixture()
                name = ci.archive_name(s.version)
                if case == "inner sums":
                    records["1.0.1.SHA256SUMS.txt"] = records["1.0.1.SHA256SUMS.txt"].replace(
                        hashlib.sha256(s.main_bytes).hexdigest().encode(), b"4" * 64)
                elif case == "missing member":
                    del records["1.0.1.assets.json"]
                elif case == "optional source record":
                    records["1.0.1.engine-sources.json"] = b"{}"
                packed = s.files[name] = packed_records(records.items())
                if case == "missing runtime":
                    del s.files[s.main]
                if case == "stray flat":
                    s.files["1.0.1.md"] = s.notes.encode()
                s.release["assets"] = [{"name": n, "digest": "sha256:" + hashlib.sha256(b).hexdigest()}
                                       for n, b in s.files.items()]
                if case in {"missing digest", "wrong digest"}:
                    item = next(a for a in s.release["assets"] if a["name"] == name)
                    item["digest"] = None if case == "missing digest" else "sha256:" + "0" * 64
                d = Path(tmp)
                if case != "without archive":
                    (d / name).write_bytes(packed)
                if case == "wrong local hash":
                    s.files[name] = b"different bytes"
                (d / "release.json").write_text(json.dumps(s.release), encoding="utf-8")
                (d / "downloaded").write_text(s.downloaded(), encoding="utf-8")
                (d / "sums").write_bytes(s.files["SHA256SUMS.txt"])
                with (mock.patch.object(ci, "check_attachment_target") as check_target,
                      mock.patch("sys.stdout", new_callable=io.StringIO) as output):
                    code = ci.main(["verify-release", "--repo", REPO, "--version", s.version,
                                    "--release-json", str(d / "release.json"), "--downloaded", str(d / "downloaded"),
                                    "--sums-asset", str(d / "sums")], gh=s.gh)
                self.assertEqual(code, int(bool(error)), output.getvalue())
                if error:
                    self.assertIn(error, output.getvalue())
                else:
                    check_target.assert_called_once_with(s.version, s.rel)

    def test_archive_rejects_bad_names_duplicates_and_large_members(self):
        import release_records
        s, files = self.attachment_fixture()
        for name, value in [("../1.0.1.md", b""), ("sub/1.0.1.md", b""), ("index.json", b""),
                            ("1.0.1.md", b"twice"), ("1.0.1.engine-sources.json", bytes(16 * 1024 * 1024 + 1))]:
            with self.subTest(name=name), warnings.catch_warnings():
                warnings.filterwarnings("ignore", message="Duplicate name:", category=UserWarning)
                raw = packed_records([*files.items(), (name, value)])
                with self.assertRaises(ValueError) as caught:
                    release_records.read_archive(raw, s.version)
                self.assertIn(name, str(caught.exception))
        # the last member's central directory record claims more bytes than the member holds
        raw = bytearray(packed_records(files.items()))
        record = raw.rindex(b"PK\x01\x02")
        raw[record + 24:record + 28] = (500).to_bytes(4, "little")
        with self.assertRaisesRegex(ValueError, "not the size the archive declares"):
            release_records.read_archive(bytes(raw), s.version)

    def check(self, s, *needles):
        problems, info = s.run()
        if not needles:
            self.assertEqual(problems, [], problems)
            return info
        text = "\n".join(problems)
        for n in needles:
            self.assertIn(n, text)
        return problems

    def test_good_draft(self):
        info = self.check(VerifyScenario())
        self.assertIn(f"#250 的合并提交和审过的头 `{VerifyScenario().head[:12]}` 树相同", info)
        self.check(VerifyScenario(target="branch"))

    def test_release_lines_and_strict_versions(self):
        for version in ("0.54.0", "1.0.0"):
            with self.subTest(version=version):
                self.check(VerifyScenario(target="branch", version=version))
                self.check(VerifyScenario(version=version))
        bad_branch = VerifyScenario(version="1.0.0")
        bad_branch.gh.refs[(REPO, "heads/release/0.0")] = bad_branch.gh.refs.pop((REPO, "heads/release/1.0"))
        self.check(bad_branch, "release/1.0")
        for version in ("1.0", "01.0.0", "1.00.0", "1.0.0-beta", "1.0.0\n"):
            with self.subTest(version=version):
                self.check(VerifyScenario(version=version), "版本号不是 X.Y.Z")

    def test_major_release_issue_file_and_tag(self):
        g = FakeGitHub()
        tag = "v1.0.0"
        rel = g.commit(REPO, "major-release")
        g.refs[(REPO, f"tags/{tag}")] = rel
        g.releases[(REPO, tag)] = {"tag_name": tag, "draft": False}
        g.files[(REPO, "release/1.0.0.issues.json", rel)] = json.dumps(
            {"version": "1.0.0", "manager": "1.0.0", "issues": []}).encode()
        code, lines = ci.close_issues(g, REPO, tag, dry_run=True)
        self.assertEqual(code, 0, lines)
        code, lines = ci.close_issues(g, REPO, "v1.0", dry_run=True)
        self.assertEqual(code, 1)
        self.assertIn("tag 不是 vX.Y.Z", lines[0])
        self.assertEqual(g.calls, [])

    def test_published_with_tag(self):
        s = VerifyScenario()
        s.release["draft"] = False
        s.gh.refs[(REPO, f"tags/{TAG}")] = s.rel
        self.check(s)
        s.gh.refs[(REPO, f"tags/{TAG}")] = s.head
        self.check(s, "已经在")

    def test_downloaded_asset_differs(self):
        s = VerifyScenario()
        s.files[s.main] = b"tampered"
        s.release["assets"][0]["digest"] = f"sha256:{hashlib.sha256(b'tampered').hexdigest()}"
        self.check(s, f"附件 {s.main} 下载下来是")

    def test_github_digest_differs(self):
        s = VerifyScenario()
        s.release["assets"][1]["digest"] = "sha256:" + "0" * 64
        self.check(s, "GitHub 摘要")

    def test_sums_asset_differs_from_commit(self):
        s = VerifyScenario()
        s.files["SHA256SUMS.txt"] = s.sums.replace(s.sums[:4], b"0000", 1)
        s.release["assets"][2]["digest"] = f"sha256:{hashlib.sha256(s.files['SHA256SUMS.txt']).hexdigest()}"
        self.check(s, "附件 SHA256SUMS.txt 的内容")
        s = VerifyScenario()
        s.files["SHA256SUMS.txt"] += b"x"   # the GitHub digest still names the original bytes
        self.check(s, "附件 SHA256SUMS.txt 的 GitHub 摘要")

    def test_asset_set(self):
        s = VerifyScenario()
        s.files["extra.txt"] = b"x"
        s.release["assets"].append({"name": "extra.txt", "digest": None})
        self.check(s, "附件应该正好是")
        s = VerifyScenario()
        del s.files[s.src]
        s.release["assets"] = [a for a in s.release["assets"] if a["name"] != s.src]
        self.check(s, "附件应该正好是")
        s = VerifyScenario()
        del s.files[s.src]
        self.check(s, "下载到的")

    def test_sums_file_must_list_the_two_zips(self):
        s = VerifyScenario()
        s.sums = s.sums.split(b"\n")[0] + b"\n"
        s.gh.files[(REPO, f"release/{VER}.SHA256SUMS.txt", s.rel)] = s.sums
        s.files["SHA256SUMS.txt"] = s.sums
        s.release["assets"][2]["digest"] = None
        self.check(s, "应该正好列")

    def test_both_packages_must_be_recorded_and_attached(self):
        """ModAVD#781: a release after 0.59.0 has a standard and a full package, as its assets.json lists them."""
        info = self.check(VerifyScenario(version="0.60.0"))
        self.assertIn(f"`{hashlib.sha256(b'full zip bytes').hexdigest()}`  ModAVD-0.60.0-win-x64-full.zip", info)

        def record(change):
            s = VerifyScenario(version="0.60.0")
            change(s.assets)
            s.gh.files[(REPO, "release/0.60.0.assets.json", s.rel)] = json.dumps(s.assets).encode()
            return s
        full, main = "ModAVD-0.60.0-win-x64-full.zip", "ModAVD-0.60.0-win-x64.zip"
        for change, error in ((lambda a: a.pop(full), f"does not list {full}"),
                              (lambda a: a.pop(main), f"does not list {main}"),
                              (lambda a: [a[n].pop(k) for n in (full, main) for k in ("platform", "full")], "lists no package"),
                              (lambda a: a[full].update(platform="macos-arm64"), "is not named after"),
                              (lambda a: a[full].update(platform="linux-x64"), "is not named after"),
                              (lambda a: a[full].update(full=False), "is not named after"),
                              (lambda a: a[full].pop("full"), "is not named after"),
                              (lambda a: a.update({"ModAVD-0.60.0-linux-x64.zip": {**a[main], "platform": "linux-x64"}}),
                               "is not named after"),
                              (lambda a: a.update({"ModAVD-0.60.0-linux-x64.tar.gz": {**a[main], "platform": "linux-x64"}}),
                               "应该正好列"),
                              (lambda a: a.update({"ModAVD-0.60.0-macos-arm64.dmg": {**a[main], "platform": "macos-arm64"}}),
                               "is not named after"),
                              (lambda a: a[full].update(sha256="0" * 64), "哈希和校验表不一样")):
            with self.subTest(error=error):
                self.check(record(change), error)
        s = VerifyScenario(version="0.60.0")
        del s.gh.files[(REPO, "release/0.60.0.assets.json", s.rel)]
        self.check(s, "包列表不对")
        for name, body, error in ((full, None, "附件应该正好是"), (full, b"tampered", f"附件 {full} 下载下来是"),
                                  ("ModAVD-0.60.0-linux-x64.zip", b"x", "附件应该正好是")):
            with self.subTest(name=name, body=body):
                s = VerifyScenario(version="0.60.0")
                if body is None:
                    del s.files[name]
                else:
                    s.files[name] = body
                s.release["assets"] = [{"name": n, "digest": None} for n in s.files]
                self.check(s, error)

    def test_release_with_the_platforms_it_declares(self):
        """Every platform may miss a release. The files are the packages that assets.json lists plus the sources of each."""
        extension = release_records.EXTENSIONS

        def scenario(windows, others):
            """`others`: the files of these platforms, the package of each first."""
            s = VerifyScenario(version="0.60.0")
            if not windows:
                s.assets.clear()
                s.files = {}
            for platform in others:
                for name, more in ((f"ModAVD-0.60.0-{platform}{extension[platform]}", {"platform": platform, "full": False}),
                                   (f"ModAVD-0.60.0-{platform}-sources.tar.gz", {})):
                    s.files[name] = name.encode()
                    s.assets[name] = {"bytes": len(name), "sha256": hashlib.sha256(name.encode()).hexdigest(), **more}
            sums = "".join(f"{hashlib.sha256(b).hexdigest()}  {n}\n" for n, b in sorted(s.files.items()) if n != "SHA256SUMS.txt").encode()
            s.files["SHA256SUMS.txt"] = sums
            s.gh.files[(REPO, "release/0.60.0.SHA256SUMS.txt", s.rel)] = sums
            s.gh.files[(REPO, "release/0.60.0.assets.json", s.rel)] = json.dumps(s.assets).encode()
            s.release["assets"] = [{"name": n, "digest": "sha256:" + hashlib.sha256(b).hexdigest()} for n, b in s.files.items()]
            return s
        for others in (["linux-x64"], ["macos-arm64"], ["linux-x64", "macos-arm64"]):
            self.assertFalse([line for line in self.check(scenario(True, others)) if "make_latest" in line])
            self.assertTrue([line for line in self.check(scenario(False, others)) if "make_latest=false" in line])
            for windows in (True, False):
                for name in release_records.release_files("0.60.0", [release_records.platform_package("0.60.0", p) for p in others]):
                    with self.subTest(others=others, windows=windows, name=name):
                        s = scenario(windows, others)
                        del s.files[name]
                        s.release["assets"] = [a for a in s.release["assets"] if a["name"] != name]
                        self.check(s, "附件应该正好是")
        s = scenario(False, ["linux-x64"])   # sources that no package goes with
        del s.assets["ModAVD-0.60.0-linux-x64.tar.gz"]
        s.gh.files[(REPO, "release/0.60.0.assets.json", s.rel)] = json.dumps(s.assets).encode()
        self.check(s, "lists no package")

    def test_a_release_without_windows_closes_no_issue_by_its_pr(self):
        s = Scenario()
        linux = {"ModAVD-0.60.0-linux-x64.tar.gz": {"platform": "linux-x64", "full": False}}
        mac = {"ModAVD-0.60.0-macos-arm64.zip": {"platform": "macos-arm64", "full": False}}
        windows = {p["file"]: {"platform": p["platform"], "full": p["full"]} for p in release_records.release_packages("0.60.0")}
        tag, version = "v0.60.0", "0.60.0"
        s.gh.releases[(REPO, tag)] = {"tag_name": tag, "draft": False}
        s.gh.refs[(REPO, f"tags/{tag}")] = s.rel
        s.gh.refs[(MGR, f"tags/{tag}")] = s.gtag
        s.gh.files[(REPO, f"release/{version}.issues.json", s.rel)] = ci.dump_issues(
            {"version": version, "manager": version, "issues": s.entries}).encode("utf-8")

        def actions(assets):
            s.gh.files[(REPO, f"release/{version}.assets.json", s.rel)] = json.dumps(assets).encode()
            code, lines = ci.close_issues(s.gh, REPO, tag, dry_run=True)
            self.assertEqual(code, 0, lines)
            return {int(line.split()[1][1:]): line for line in lines if line.startswith("| #")}
        self.assertIn("关掉", actions({**windows, **linux, **mac})[201])
        for others in (linux, mac, {**linux, **mac}):
            only = actions(others)
            self.assertEqual([n for n, line in only.items() if "关掉" in line], [206])   # the entry without a PR
            self.assertIn("不带 Windows", only[201])
        s.gh.files[(REPO, f"release/{version}.assets.json", s.rel)] = b"{}"
        self.assertEqual(ci.close_issues(s.gh, REPO, tag)[0], 1)
        self.assertEqual(s.gh.calls, [])

    def test_workflows_skip_a_release_without_a_windows_package(self):
        folder = ROOT / ".github/workflows"
        for name in ("mirrorchyan_release.yml", "mirrorchyan_release_note.yml"):
            text = (folder / name).read_text(encoding="utf-8")
            pattern, = re.findall(r'test\("(.+)"\)', text)
            rule = re.compile(pattern.replace("\\\\", "\\"))
            names = [*release_records.release_files("1.2.3", release_records.release_packages("1.2.3")), "ModAVD-37.2.10-mas32.zip",
                     *release_records.release_files("1.2.3", [release_records.platform_package("1.2.3", p) for p in ("linux-x64", "macos-arm64")]),
                     "window-win-x64.zip"]
            self.assertEqual([n for n in names if rule.search(n)], ["ModAVD-1.2.3-win-x64.zip", "ModAVD-37.2.10-mas32.zip"])
            steps = re.split(r"(?m)^      - ", text)[1:]
            self.assertIn("id: windows-package", steps[0])
            for step in steps[1:]:
                self.assertIn("if: ${{ steps.windows-package.outputs.found == 'true' }}", step)
        self.assertIn("startsWith(github.event.release.tag_name, 'v')", (folder / "close-released-issues.yml").read_text(encoding="utf-8"))

    def test_published_records_read_as_one_package(self):
        """Every release so far: one package, no list; the same check has to go on reading them."""
        root = ROOT / "release"
        read = 0
        for path in root.glob("*.assets.json"):
            version = path.name.removesuffix(".assets.json")
            if ci.VERSION_RE.fullmatch(version) and tuple(map(int, version.split("."))) <= release_records.LAST_SINGLE_PACKAGE:
                assets = json.loads(path.read_text(encoding="utf-8"))
                if f"ModAVD-{version}-win-x64.zip" not in assets:
                    continue   # the first ones had other names
                self.assertEqual(release_records.recorded_packages(version, assets),
                                 [{"file": f"ModAVD-{version}-win-x64.zip", "platform": "win-x64", "full": False}])
                self.assertEqual(set(ci.parse_sums((root / f"{version}.SHA256SUMS.txt").read_text(encoding="utf-8"))),
                                 {f"ModAVD-{version}-win-x64.zip", f"ModAVD-{version}-sources.zip"})
                read += 1
        self.assertGreater(read, 20)

    def test_mirror_takes_only_the_standard_package(self):
        """The upload action hands this pattern to a release downloader (minimatch) and uploads what it matches."""
        text = (ROOT / ".github/workflows/mirrorchyan_release.yml").read_text(encoding="utf-8")
        pattern, = re.findall(r"(?m)^\s+filename: '(.+)'$", text)
        head, options, tail = re.fullmatch(r"([^{]*)\{([^{}]*)\}([^{}]*)", pattern).groups()
        rules = []
        for option in options.split(","):
            glob = head + option + tail
            self.assertRegex(glob, r"^[A-Za-z0-9.*-]+(\+\(\[0-9\]\)[A-Za-z0-9.*-]+)?$")   # only what is translated here
            rules.append(re.escape(glob).replace(r"\+\(\[0\-9\]\)", "[0-9]+").replace(r"\*", "[^/]*"))
        names = [f"ModAVD-1.2.3-{kind}.zip" for kind in ("win-x64", "win-x64-full", "sources", "release-record", "linux-x64", "macos-arm64")]
        names += ["ModAVD-37.2.10-mas32.zip", "ModAVD-37.2.10-mas32-sources.zip", "SHA256SUMS.txt"]
        self.assertEqual([n for n in names if any(re.fullmatch(r, n) for r in rules)],
                         ["ModAVD-1.2.3-win-x64.zip", "ModAVD-37.2.10-mas32.zip"])
        self.assertEqual({p["full"] for p in release_records.release_packages("1.2.3") if any(re.fullmatch(r, p["file"]) for r in rules)},
                         {False})

    def test_title_tag_notes(self):
        s = VerifyScenario()
        s.release["name"] = "ModAVD 0.42"
        self.check(s, "标题")
        s = VerifyScenario()
        s.release["body"] += "多一行"
        self.check(s, "Release 说明")

    def test_commit_must_be_on_the_release_branch(self):
        s = VerifyScenario()
        other = s.gh.commit(REPO, "other", ["m0"], tree=h("reltree"))
        s.release["target_commitish"] = other
        self.check(s, "不在 release/0.42 上")
        s = VerifyScenario()
        s.release["target_commitish"] = "main"
        self.check(s, "既不是提交也不是")

    def test_release_pr(self):
        s = VerifyScenario()
        s.gh.commit_pull_list[s.rel] = []
        self.check(s, "找到 0 个")
        s = VerifyScenario()
        s.gh.commit_pull_list[s.rel][0]["base"] = {"ref": "main"}
        self.check(s, "找到 0 个")
        s = VerifyScenario()
        # the release commit is only one of the PR's commits, not its merge commit
        s.gh.commit_pull_list[s.rel][0]["merge_commit_sha"] = h("someothermerge")
        self.check(s, "找到 0 个")
        s = VerifyScenario()
        s.gh.pulls[(REPO, 250)]["body"] = "no line"
        self.check(s, "现在 0 行")
        s = VerifyScenario()
        s.gh.pulls[(REPO, 250)]["body"] += f"Reviewed-Head: {s.head}\n"
        self.check(s, "现在 2 行")
        s = VerifyScenario()
        s.gh.pulls[(REPO, 250)]["body"] = f"Reviewed-Head: {s.head[:12]}"
        self.check(s, "正好有一行")

    def test_reviewed_head_must_be_in_the_pr_with_the_same_tree(self):
        s = VerifyScenario()
        s.gh.trees[s.head] = h("older tree")
        self.check(s, "内容和审过的头")
        s = VerifyScenario()
        s.gh.pull_commit_list[(REPO, 250)] = [h("prfirst")]
        self.check(s, "不是这个 PR 的提交")

    def test_command_line(self):
        s = VerifyScenario()
        with tempfile.TemporaryDirectory() as d:
            rel, down, summary = Path(d) / "release.json", Path(d) / "sums.txt", Path(d) / "summary.md"
            rel.write_text(json.dumps(s.release), encoding="utf-8")
            down.write_text(s.downloaded(), encoding="utf-8")
            asset = Path(d) / "asset.txt"
            asset.write_bytes(s.files["SHA256SUMS.txt"])
            argv = ["verify-release", "--repo", REPO, "--version", VER, "--release-json", str(rel), "--downloaded", str(down),
                    "--sums-asset", str(asset), "--summary", str(summary)]
            with mock.patch("sys.stdout", io.StringIO()):
                self.assertEqual(ci.main(argv, gh=s.gh), 0)
                self.assertIn("可以发布", summary.read_text(encoding="utf-8"))
                s.files[s.main] = b"x"
                down.write_text(s.downloaded(), encoding="utf-8")
                self.assertEqual(ci.main(argv, gh=s.gh), 1)
                self.assertIn("不能发布", summary.read_text(encoding="utf-8"))
                down.write_text(VerifyScenario().downloaded(), encoding="utf-8")
                self.assertEqual(ci.main(argv, gh=s.gh), 0)
                asset.unlink()   # no SHA256SUMS.txt asset was downloaded
                summary.unlink()
                self.assertEqual(ci.main(argv, gh=s.gh), 1)
            self.assertIn("附件 SHA256SUMS.txt 的内容", summary.read_text(encoding="utf-8"))


class Pagination(unittest.TestCase):
    def test_next_link_must_stay_on_the_api(self):
        api = ci.Api("t", base="https://api.example.invalid")
        pages = iter([(b"[1]", {"Link": '<https://api.example.invalid/x?page=2>; rel="next"'}), (b"[2]", {"Link": '<https://evil.invalid/x?page=3>; rel="next"'})])
        with mock.patch.object(api, "_call", side_effect=lambda *a, **k: next(pages)):
            with self.assertRaisesRegex(RuntimeError, "left the API"):
                api.pages("x")


if __name__ == "__main__":
    unittest.main()
