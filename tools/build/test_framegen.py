"""Offline tests for framegen.py: local archives and a local Git repository stand in for the SDKs."""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import framegen

IDENTITY = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.com"}


def run(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True, env=os.environ | IDENTITY).strip()


class PrepareTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.out = self.root / "out"
        self.archive = self.root / "sdk.zip"
        with zipfile.ZipFile(self.archive, "w") as target:
            target.writestr("include/sl.h", "header")
            target.writestr("bin/x64/sl.interposer.dll", "library")
        self.upstream = self.repository("upstream", {"api/ffx.h": "ffx\n", "signedbin/amd.dll": "library"})
        run(self.upstream, "config", "uploadpack.allowFilter", "true")
        run(self.upstream, "config", "uploadpack.allowAnySHA1InWant", "true")
        self.gfxstream = self.repository("gfxstream", {framegen.WIRE: "wire v4\n"})
        self.pins = {
            "git": {"version": "1", "option": "GIT_ROOT", "url": self.upstream.as_uri(),
                    "commit": run(self.upstream, "rev-parse", "HEAD"), "paths": ["api"]},
            "zip": {"version": "1", "option": "ZIP_ROOT", "url": self.archive.as_uri(),
                    "sha256": hashlib.sha256(self.archive.read_bytes()).hexdigest(), "paths": ["include"]},
        }
        for name, value in (("PINS", self.root / "pins.json"), ("SERIES", self.root / "series.json")):
            patch = mock.patch.object(framegen, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.series(run(self.gfxstream, "rev-parse", "HEAD"))
        sleep = mock.patch.object(framegen.time, "sleep")
        sleep.start()
        self.addCleanup(sleep.stop)

    def repository(self, name, files):
        repo = self.root / name
        repo.mkdir()
        run(repo, "init", "-q")
        run(repo, "config", "core.autocrlf", "false")
        for path, text in files.items():
            (repo / path).parent.mkdir(parents=True, exist_ok=True)
            (repo / path).write_bytes(text.encode())
        run(repo, "add", ".")
        run(repo, "commit", "-q", "-m", "files")
        return repo

    def series(self, head):
        framegen.SERIES.write_text(json.dumps([{"dir": "engine/gfxstream/1", "head": head}]), encoding="utf-8")

    def prepare(self, **kwargs):
        framegen.PINS.write_text(json.dumps(self.pins), encoding="utf-8")
        with contextlib.redirect_stderr(io.StringIO()):
            return framegen.prepare(self.out, self.gfxstream, **kwargs)

    def test_only_headers_are_written_and_every_option_is_returned(self):
        options = self.prepare()
        self.assertEqual({k: v.name for k, v in options.items()},
                         {"GIT_ROOT": "git", "ZIP_ROOT": "zip", "MODAVD_CAPTURE_V4_INCLUDE_DIR": "capture-v4"})
        written = {p.relative_to(self.out).as_posix(): p.read_bytes() for p in self.out.rglob("*")
                   if p.is_file() and "dl" not in p.relative_to(self.out).parts}
        self.assertEqual(written, {"git/api/ffx.h": b"ffx\n", "zip/include/sl.h": b"header",
                                   "capture-v4/capture-v4-wire.h": b"wire v4\n"})

    def test_cache_works_offline_and_repairs_changed_headers(self):
        self.prepare()
        header, kept = self.out / "zip/include/sl.h", self.out / "git/api/ffx.h"
        header.write_text("changed")
        (self.out / "zip/include/extra.h").write_text("extra")
        os.utime(kept, (1, 1))
        self.archive.unlink()
        self.upstream.rename(self.root / "gone")
        self.prepare()
        self.assertEqual(header.read_bytes(), b"header")
        self.assertFalse((self.out / "zip/include/extra.h").exists())
        self.assertEqual(kept.stat().st_mtime, 1)

    def test_damaged_cache_is_downloaded_again(self):
        self.prepare()
        cached = self.out / "dl/sdk.zip"
        cached.write_bytes(b"damaged")
        self.prepare()
        self.assertEqual(framegen.sha256(cached), self.pins["zip"]["sha256"])

    def test_wrong_archive_stops(self):
        self.pins["zip"]["sha256"] = "0" * 64
        with self.assertRaisesRegex(framegen.FramegenError, "SHA-256"):
            self.prepare()
        self.assertEqual([p.name for p in (self.out / "dl").iterdir()], ["git"])

    def test_unreachable_archive_stops(self):
        self.archive.unlink()
        with self.assertRaisesRegex(framegen.FramegenError, "cannot download"):
            self.prepare()

    def test_unknown_commit_stops(self):
        self.pins["git"]["commit"] = "0" * 40
        with self.assertRaisesRegex(framegen.FramegenError, "git fetch failed"):
            self.prepare()

    def test_unreachable_repository_stops(self):
        self.upstream.rename(self.root / "gone")
        with self.assertRaisesRegex(framegen.FramegenError, "git fetch failed"):
            self.prepare()

    def test_sdk_without_a_wanted_directory_stops(self):
        self.pins["zip"]["paths"].append("inc")
        with self.assertRaisesRegex(framegen.FramegenError, "lacks inc"):
            self.prepare()

    def test_engine_without_the_v4_header_stops(self):
        self.series(self.pins["git"]["commit"])
        with self.assertRaisesRegex(framegen.FramegenError, "Register the engine patches"):
            self.prepare()
        self.prepare(commit=run(self.gfxstream, "rev-parse", "HEAD"))

    def test_real_pins_are_complete(self):
        pins = json.loads((HERE / "framegen-sdk.json").read_bytes())
        self.assertEqual({p["option"] for p in pins.values()},
                         {f"MODAVD_HOST_FRAMEGEN_{n}_SDK_ROOT" for n in ("FSR", "XESS", "DLSS")})
        for pin in pins.values():
            self.assertRegex(pin["url"], r"^https://github\.com/")
            self.assertRegex(pin.get("commit") or pin["sha256"], r"^([0-9a-f]{40}|[0-9a-f]{64})$")


class CheckTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.install = Path(temporary.name)

    def window(self, leave_out=None):
        # .mdpr is always there: it must not count as a backend
        parts = [b"MZ .mdpr MAVDPR1"] + [m for name, m in framegen.MARKERS.items() if name != leave_out]
        (self.install / "fishtank.exe").write_bytes(b"\0\0".join(parts))

    def test_complete_window_passes(self):
        self.window()
        (self.install / "lib64").mkdir()
        (self.install / "lib64/sl.pak").write_bytes(b"Slovenian")
        self.assertEqual(framegen.check(self.install), list(framegen.MARKERS))

    def test_each_missing_part_is_named(self):
        for name in framegen.MARKERS:
            with self.subTest(name):
                self.window(leave_out=name)
                with self.assertRaises(framegen.FramegenError) as caught:
                    framegen.check(self.install)
                self.assertIn(name, str(caught.exception))

    def test_vendor_libraries_are_refused_anywhere(self):
        self.window()
        (self.install / "dlss").mkdir()
        for name in ("amd_fidelityfx_loader_dx12.dll", "libxess_fg.dll", "libxell.dll", "dlss/sl.interposer.dll",
                     "dlss/nvngx_dlssg.dll", "dlss/NvLowLatencyVk.dll"):
            with self.subTest(name):
                (self.install / name).write_bytes(b"x")
                with self.assertRaisesRegex(framegen.FramegenError, "must not ship"):
                    framegen.check(self.install)
                (self.install / name).unlink()

    def test_release_inventory_has_no_vendor_libraries(self):
        for name in (HERE / "window-runtime-files.txt").read_text(encoding="utf-8").split():
            path = self.install / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"x")
        self.window()
        framegen.check(self.install)

    def test_command_line_exit_codes(self):
        self.window()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(framegen.main(["check", "--install", str(self.install)]), 0)
            self.window(leave_out="XeSS")
            self.assertEqual(framegen.main(["check", "--install", str(self.install)]), 1)


if __name__ == "__main__":
    unittest.main()
