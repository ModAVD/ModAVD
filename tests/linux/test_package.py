"""Exercise Linux packaging and updates without running ModAVD or using a real SDK."""

import errno
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ports/linux"))
import package as linux
import update


ELF = b"\x7fELF\x02\x01" + bytes(12) + b"\x3e\x00"
BASE = "ModAVD-1.2.3-linux-x64"


class DesktopFixture(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.flutter = self.root / "flutter.tar.gz"
        self.window = self.root / "ui/fishtank"
        self.licenses = self.root / "LICENSES"
        self.output = self.root / "out" / (BASE + ".tar.gz")
        self.files = {}
        for name in linux.REQUIRED:
            if name.startswith(("ui/fishtank/", "LICENSES/")):
                path = self.root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(ELF)
                path.chmod(0o755)
            else:
                self.files[name] = ELF
        self.link = self.window / "lib64/libprotobuf.so"
        self.link.symlink_to("libprotobuf.so.28")
        self.link.with_name("libprotobuf.so.28").write_bytes(ELF)
        self.bundle()

    def bundle(self, extra=None):
        with tarfile.open(self.flutter, "w:gz") as archive:
            for name in (".", "./sdk", "./ui/flutter/lib", "./ui/flutter/data"):
                entry = tarfile.TarInfo(name)
                entry.type = tarfile.DIRTYPE
                archive.addfile(entry)
            for name, data in self.files.items():
                entry = tarfile.TarInfo("./" + name)
                entry.mode = 0o755
                entry.size = len(data)
                archive.addfile(entry, io.BytesIO(data))
            if extra:
                archive.addfile(extra)
        self.sha = linux.digest(self.flutter)

    def create(self, version="1.2.3"):
        return linux.create(version, self.flutter, self.sha, self.window, self.licenses, self.output)


class DesktopArchive(DesktopFixture):
    def test_layout_permissions_and_reproducibility(self):
        result = self.create()
        self.assertEqual(result["sha256"], linux.digest(self.output))
        with tarfile.open(self.output) as archive:
            self.assertEqual({p.name.split("/")[0] for p in archive}, {BASE})
            self.assertTrue(archive.getmember(BASE + "/sdk").isdir())
            for name in linux.PROGRAMS | {"install-desktop.sh"}:
                entry = archive.getmember(BASE + "/" + name)
                self.assertEqual((entry.mode, entry.uid, entry.gid), (0o755, 0, 0))
            link = archive.getmember(BASE + "/ui/fishtank/lib64/libprotobuf.so")
            self.assertEqual(link.linkname, "libprotobuf.so.28")
            with archive.extractfile(BASE + "/modavd-manifest.json") as f:
                manifest = json.load(f)
            self.assertIn("update.sh", manifest.pop("files"))
            self.assertEqual(manifest.pop("format"), "modavd-linux-desktop-v1")
            self.assertEqual(manifest, {"version": "1.2.3", "platform": "linux-x64", "flutterui_sha256": self.sha})
        with self.assertRaises(ValueError):
            self.create()
        self.output.unlink()
        (self.window / "fishtank").touch()
        self.assertEqual(result, self.create())

    def test_refuse_wrong_digest_version_and_output(self):
        for version in ("1.2", "1.2.03", "v1.2.3", "1.2.4"):
            with self.subTest(version=version), self.assertRaises(ValueError):
                self.create(version)
        self.sha = "0" * 64
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.create()
        self.assertFalse(self.output.exists())

    def test_reject_runtime_state_and_unsafe_members(self):
        for name in ("sdk/emulator/emulator", "avd/guest", "mas-avd.json", "logs/log.txt", "ui/fishtank/fishtank",
                     "ui/flutter/lib/../../../escape", "/outside", "ui/flutter/data/.secret", "modavd"):
            self.bundle(tarfile.TarInfo(name))
            with self.subTest(name=name), self.assertRaises((ValueError, FileExistsError)):
                self.create()
        entry = tarfile.TarInfo("ui/flutter/lib/link.so")
        entry.type, entry.linkname = tarfile.SYMTYPE, "/outside"
        self.bundle(entry)
        with self.assertRaises(ValueError):
            self.create()
        self.assertFalse(self.output.exists())

    def test_refuse_incomplete_or_wrong_architecture(self):
        self.files["modavd-gui"] = b"not an ELF"
        self.bundle()
        with self.assertRaisesRegex(ValueError, "x86_64"):
            self.create()
        self.files["modavd-gui"] = ELF
        self.bundle()
        window = self.window / "fishtank"
        window.chmod(0o644)
        with self.assertRaisesRegex(ValueError, "executable"):
            self.create()
        window.chmod(0o755)
        (self.window / "lib64/qt/plugins/platforms/libqxcbAndroidEmu.so").unlink()
        with self.assertRaisesRegex(ValueError, "libqxcb"):
            self.create()
        self.assertFalse(self.output.exists())

    def test_reject_external_window_link_extra_files_and_missing_license(self):
        self.link.unlink()
        self.link.symlink_to(self.flutter)
        with self.assertRaisesRegex(ValueError, "link"):
            self.create()
        self.link.unlink()
        extra = self.window / "logs.txt"
        extra.touch()
        with self.assertRaisesRegex(ValueError, "logs.txt"):
            self.create()
        extra.unlink()
        (self.licenses / "Fishtank-NOTICE.txt").unlink()
        with self.assertRaisesRegex(ValueError, "Fishtank-NOTICE"):
            self.create()
        self.assertFalse(self.output.exists())


@unittest.skipUnless(sys.platform == "linux", "Linux update checks use /proc")
class DesktopUpdate(DesktopFixture):
    def extract(self, version):
        base = f"ModAVD-{version}-linux-x64"
        self.output = self.root / "out" / (base + ".tar.gz")
        self.create(version)
        with tarfile.open(self.output) as archive:
            archive.extractall(self.root / "test installs", filter="data")
        return self.root / "test installs" / base

    def setUp(self):
        super().setUp()
        self.cache = self.root / "cache"
        self.enterContext(mock.patch.dict(os.environ, XDG_CACHE_HOME=str(self.cache)))
        self.old = self.extract("1.2.3")
        self.old_files = update.inventory(self.old)
        self.files["modavd"] += b"new CLI"
        self.files["modavd-gui"] += b"new manager"
        self.files["ui/flutter/modavd_fluent"] += b"new UI"
        self.link.unlink()
        self.link.with_name("libprotobuf.so.28").rename(self.link.with_name("libprotobuf.so.29"))
        self.link.symlink_to("libprotobuf.so.29")
        self.bundle()
        self.new = self.extract("1.2.10")

    def assertOldIntact(self):
        self.assertEqual(update.verify(self.old), (1, 2, 3))
        self.assertEqual(update.inventory(self.old), self.old_files)
        self.assertFalse(list(self.old.glob(".modavd-update-*")))
        self.assertFalse(list(self.old.glob("RECOVERY-*.txt")))

    def run_handoff(self, decision, **kwargs):
        args = ["--root", str(self.old), "--no-window"]
        with (self.output.open("rb") as stream, mock.patch.object(sys, "stdin", io.StringIO(decision)),
              mock.patch.object(sys, "stdout", io.StringIO()) as out, mock.patch.object(update, "restart") as restart,
              mock.patch.object(update, "wait_for_exit", **kwargs) as wait):
            update.handoff(self.old, stream, "1.2.10", linux.digest(self.output), args)
            self.assertEqual(out.getvalue(), "ready\n")
            self.assertFalse(list(self.old.glob(".modavd-download-*")))
            self.assertEqual(wait.called, restart.called)
            return restart

    def test_gui_commit_and_cancel(self):
        for decision in ["", "unexpected\n"]:
            self.run_handoff(decision).assert_not_called()
            self.assertOldIntact()
        restart = self.run_handoff("commit\n")
        restart.assert_called_once_with(self.old, ["--root", str(self.old), "--no-window"], None)
        self.assertEqual(update.verify(self.old), (1, 2, 10))

    def test_gui_quit_timeout_retains_old(self):
        timeout = ValueError("busy")
        restart = self.run_handoff("commit\n", side_effect=timeout)
        restart.assert_called_once_with(self.old, ["--root", str(self.old), "--no-window"], timeout)
        self.assertOldIntact()

    def test_disk_full_during_unpack_never_requests_shutdown(self):
        with (self.output.open("rb") as stream, mock.patch.object(sys, "stdout", io.StringIO()) as out,
              mock.patch.object(shutil, "copyfileobj", side_effect=OSError(errno.ENOSPC, "disk full")),
              self.assertRaises(OSError) as failure):
            update.handoff(self.old, stream, "1.2.10", linux.digest(self.output), ["--root", str(self.old)])
        self.assertEqual(failure.exception.errno, errno.ENOSPC)
        self.assertEqual(out.getvalue(), "")
        self.assertFalse(list(self.old.glob(".modavd-download-*")))
        self.assertOldIntact()

    def test_gui_failure_after_shutdown_rolls_back_before_restart(self):
        rename = Path.rename
        failure = OSError("cannot install manager")

        def fail(path, dest):
            if dest == self.old / "modavd-gui" and path.parent.name == "new":
                raise failure
            return rename(path, dest)

        with mock.patch.object(Path, "rename", fail):
            restart = self.run_handoff("commit\n")
        restart.assert_called_once_with(self.old, ["--root", str(self.old), "--no-window"], failure)
        self.assertOldIntact()

    def test_gui_rejects_wrong_digest_version_or_unsafe_archive(self):
        for version, digest in [("1.2.10", "0" * 64), ("1.3.0", linux.digest(self.output))]:
            with self.output.open("rb") as stream, self.assertRaises(ValueError):
                update.unpack_download(stream, self.root / "bad", version, digest)
        for name in ("../outside", "ui/flutter/../../outside", "sdk/adb", "update.sh"):
            with tarfile.open(self.output, "w:gz") as archive:
                entry = tarfile.TarInfo("ModAVD-1.2.10-linux-x64/" + name)
                if name == "update.sh":
                    entry.type, entry.linkname = tarfile.SYMTYPE, "/outside"
                archive.addfile(entry)
            with self.output.open("rb") as stream, self.assertRaises(ValueError):
                update.unpack_download(stream, self.root / "bad", "1.2.10", linux.digest(self.output))
        self.assertFalse((self.root / "outside").exists())
        self.assertOldIntact()

    def test_update_in_place_preserves_user_state_and_links(self):
        paths = [self.old / name for name in (
            "sdk/platform-tools/adb", "avd/mas_0.avd/userdata.img", "avd/.mas_0.start.lock",
            "mas-avd.json", "logs/run.log", "ui/other/notes.txt", "custom.sh",
        )]
        for path in paths:
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_text(path.name)
        shortcut = self.old / "my-sdk"
        shortcut.symlink_to("sdk")
        nodes = [self.old, self.old / "sdk", self.old / "avd", shortcut, *paths]
        identities = [path.lstat().st_ino for path in nodes]
        run = subprocess.run(["./update.sh", self.old], cwd=self.new, capture_output=True, text=True, timeout=30)
        if os.geteuid() == 0:
            self.assertNotEqual(run.returncode, 0)
            self.assertOldIntact()
            update.install(self.new, self.old)
        else:
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertIn("1.2.10", run.stdout)
        self.assertEqual([path.lstat().st_ino for path in nodes], identities)
        for path in paths:
            self.assertEqual(path.read_text(), path.name)
        self.assertEqual(os.readlink(shortcut), "sdk")
        link = self.old / "ui/fishtank/lib64/libprotobuf.so"
        self.assertEqual(os.readlink(link), "libprotobuf.so.29")
        self.assertFalse(link.with_name("libprotobuf.so.28").exists())
        self.assertEqual(update.verify(self.old), (1, 2, 10))
        self.assertEqual(update.inventory(self.old), update.inventory(self.new))
        self.assertFalse(list(self.old.glob(".modavd-update-*")))
        self.assertFalse(list(self.old.glob("RECOVERY-*.txt")))

    def test_reject_downgrade_equal_and_overlapping_roots(self):
        same = shutil.copytree(self.old, self.root / "same", symlinks=True)
        for source, target in ((self.old, self.new), (same, self.old), (self.old, self.old),
                               (self.new, self.new / "ui"), (self.new, self.new.parent)):
            with self.subTest(source=source, target=target), self.assertRaises(ValueError):
                update.install(source, target)
        self.assertOldIntact()
        self.assertEqual(update.verify(self.new), (1, 2, 10))

    def test_reject_modified_installs_corrupt_sources_and_unsafe_links(self):
        extra = self.old / "ui/flutter/user-data"
        extra.write_text("keep")
        with self.assertRaises(ValueError):
            update.install(self.new, self.old)
        self.assertEqual(extra.read_text(), "keep")
        extra.unlink()
        (self.new / "modavd").chmod(0o644)
        with self.assertRaises(ValueError):
            update.install(self.new, self.old)
        (self.new / "modavd").chmod(0o755)
        link = self.new / "ui/fishtank/lib64/libprotobuf.so"
        link.unlink()
        link.symlink_to(self.old / "modavd")
        with self.assertRaises(ValueError):
            update.install(self.new, self.old)
        link.unlink()
        link.symlink_to("libprotobuf.so.29")
        (self.new / "modavd-gui").write_bytes(b"corrupt")
        with self.assertRaises(ValueError):
            update.install(self.new, self.old)
        self.assertOldIntact()

    def test_busy_manager_installation_and_instance(self):
        info = self.old.stat()
        key = hashlib.sha256(f"{info.st_dev}:{info.st_ino}".encode()).hexdigest()[:16]
        manager = self.cache / "ModAVD" / f"ui-{key}.lock"
        manager.parent.mkdir(mode=0o700, parents=True)
        with manager.open("wb") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with self.assertRaises(ValueError):
                update.install(self.new, self.old)
        with update.locked(self.old, os.O_RDONLY | os.O_DIRECTORY), self.assertRaises(ValueError):
            update.install(self.new, self.old)
        running = self.old / "avd/mas_1.avd/hardware-qemu.ini.lock"
        running.parent.mkdir(parents=True)
        for data in (f"{os.getpid()}\0".encode(), b"", b"0", b"invalid", b"9" * 40):
            running.write_bytes(data)
            with self.subTest(data=data), self.assertRaisesRegex(ValueError, "mas_1.avd"):
                update.install(self.new, self.old)
        self.assertOldIntact()

    def test_allow_exited_instance_without_deleting_lock(self):
        lock = self.old / "avd/mas_1.avd/hardware-qemu.ini.lock"
        lock.parent.mkdir(parents=True)
        with subprocess.Popen([sys.executable, "-c", "pass"]) as child:
            lock.write_bytes(f"{child.pid}\0\n".encode())
        self.assertEqual(update.install(self.new, self.old), "1.2.10")
        self.assertTrue(lock.exists())

    def test_untrusted_lock_does_not_block_read_or_follow_links(self):
        lock = self.old / "avd/mas_1.avd/hardware-qemu.ini.lock"
        lock.parent.mkdir(parents=True)
        lock.symlink_to(self.root / "missing")
        self.assertTrue(update.lock_alive(lock))
        lock.unlink()
        os.mkfifo(lock)
        self.assertTrue(update.lock_alive(lock))

    def test_block_active_programs_but_allow_private_adb(self):
        # A private copy of the host's sleep gives /proc a real executable at each tested path.
        for name in (*sorted(linux.PROGRAMS), "sdk/emulator/engine-next/bin/qemu-system-x86_64",
                     "sdk/platform-tools/adb"):
            with self.subTest(name=name):
                path = self.old / name
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(shutil.which("sleep"), path)
                with subprocess.Popen([path, "30"]) as child:
                    try:
                        if name.endswith("/adb"):
                            update.check_idle(self.old)
                        else:
                            with self.assertRaisesRegex(ValueError, f"PID {child.pid}"):
                                update.check_idle(self.old)
                    finally:
                        child.terminate()

    def test_termination_during_swap_leaves_recovery_instructions(self):
        child = os.fork()
        if child == 0:
            rename = Path.rename

            def terminate(path, dest):
                if dest == self.old / "modavd-gui":
                    os._exit(17)
                return rename(path, dest)

            try:
                with mock.patch.object(Path, "rename", terminate):
                    update.install(self.new, self.old)
            finally:
                os._exit(1)
        self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]), 17)
        self.assertFalse((self.old / "modavd-gui").exists())
        self.assertRecoverable()

    def test_gui_failed_rollback_preserves_backup_and_leaves_instructions(self):
        rename = Path.rename

        def fail(path, dest):
            if dest == self.old / "modavd-gui":
                raise OSError("cannot restore manager")
            return rename(path, dest)

        with (mock.patch.object(Path, "rename", fail), mock.patch.object(sys, "stdin", io.StringIO("commit\n")),
              mock.patch.object(sys, "stdout", io.StringIO()), mock.patch.object(update, "wait_for_exit"),
              mock.patch.object(update, "restart") as restart,
              self.output.open("rb") as stream, self.assertRaisesRegex(RuntimeError, "回滚未完成")):
            update.handoff(self.old, stream, "1.2.10", linux.digest(self.output), ["--root", str(self.old)])
        restart.assert_not_called()
        self.assertRecoverable()

    def assertRecoverable(self):
        work, = self.old.glob(".modavd-update-*")
        self.assertEqual((work / "old/modavd-gui").read_bytes(), ELF)
        note, = self.old.glob("RECOVERY-*.txt")
        self.assertIn(str(work), note.read_text(encoding="utf-8"))

    def test_recover_partial_swap_and_interrupted_backup(self):
        rename = Path.rename
        for interrupt in (False, True):
            def fail(path, dest):
                if interrupt and path == self.old / "ui/fishtank":
                    rename(path, dest)
                    raise KeyboardInterrupt
                if not interrupt and dest == self.old / "ui/fishtank" and path.parent.parent.name == "new":
                    raise OSError("simulated install failure")
                return rename(path, dest)

            with self.subTest(interrupt=interrupt), mock.patch.object(Path, "rename", fail):
                with self.assertRaises(KeyboardInterrupt if interrupt else OSError):
                    update.install(self.new, self.old)
                self.assertOldIntact()


if __name__ == "__main__":
    unittest.main()
