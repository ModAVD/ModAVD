"""Offline tests for fishtank.py: a fake objs tree, a fake engine tree and tiny fake PE files."""
from pathlib import Path
import struct
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import fishtank


def make_pe(imports=(), delay=(), magic=0x20B):
    """A minimal PE file whose import (and delay-load) tables name `imports` / `delay`."""
    section_va = 0x1000
    raw = 0x200
    optional_size = 240 if magic == 0x20B else 224
    directories = 112 if magic == 0x20B else 96
    regular = bytearray((len(imports) + 1) * 20)
    delayed = bytearray((len(delay) + 1) * 32)
    names = bytearray()
    base = len(regular) + len(delayed)

    def name_rva(name):
        rva = section_va + base + len(names)
        names.extend(name.encode("ascii") + b"\0")
        return rva

    for index, name in enumerate(imports):
        struct.pack_into("<I", regular, index * 20 + 12, name_rva(name))
    for index, name in enumerate(delay):
        struct.pack_into("<I", delayed, index * 32 + 4, name_rva(name))
    body = regular + delayed + names
    raw_size = (len(body) + 0x1FF) & ~0x1FF
    data = bytearray(raw + raw_size)
    data[0:2] = b"MZ"
    struct.pack_into("<I", data, 0x3C, 0x80)
    data[0x80:0x84] = b"PE\0\0"
    coff = 0x84
    struct.pack_into("<HHIIIHH", data, coff, 0x8664 if magic == 0x20B else 0x14C, 1, 0, 0, 0, optional_size, 0x22)
    optional = coff + 20
    struct.pack_into("<H", data, optional, magic)
    struct.pack_into("<I", data, optional + (108 if magic == 0x20B else 92), 16)
    struct.pack_into("<II", data, optional + directories + 8, section_va, len(regular))
    struct.pack_into("<II", data, optional + directories + 13 * 8, section_va + len(regular), len(delayed))
    section = optional + optional_size
    data[section:section + 8] = b".idata\0\0"
    struct.pack_into("<IIII", data, section + 8, len(body), section_va, raw_size, raw)
    data[raw:raw + len(body)] = body
    return bytes(data)


class Workspace(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.objs = self.root / "objs"
        self.engine = self.root / "sdk" / "emulator"
        self.engine.mkdir(parents=True)

    def tearDown(self):
        self.temporary.cleanup()

    def source(self, data):
        folder = self.objs / "distribution-fishtank" / "fishtank"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "fishtank.exe"
        path.write_bytes(data)
        return path

    def library(self, relative, data=b"library"):
        path = self.engine / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path


class ImportTable(Workspace):
    def test_reads_pe32_and_pe32plus(self):
        for magic in (0x10B, 0x20B):
            with self.subTest(magic=hex(magic)):
                path = self.root / f"pe-{magic:x}.exe"
                path.write_bytes(make_pe(["KERNEL32.dll", "libfoo.dll"], magic=magic))
                self.assertEqual(fishtank.pe_imports(path), ["KERNEL32.dll", "libfoo.dll"])

    def test_reads_delay_imports(self):
        path = self.root / "delay.exe"
        path.write_bytes(make_pe(["KERNEL32.dll"], delay=["libdelayed.dll"]))
        self.assertEqual(fishtank.pe_imports(path), ["KERNEL32.dll", "libdelayed.dll"])

    def test_rejects_a_file_that_is_not_a_pe(self):
        path = self.root / "not.exe"
        path.write_bytes(b"not a PE")
        with self.assertRaises(fishtank.FishtankError):
            fishtank.pe_imports(path)

    def test_rejects_a_truncated_pe(self):
        path = self.root / "cut.exe"
        path.write_bytes(make_pe(["KERNEL32.dll"])[:0x90])
        with self.assertRaises(fishtank.FishtankError):
            fishtank.pe_imports(path)


class Install(Workspace):
    def test_installs_the_window_program_and_finds_its_libraries(self):
        pe = make_pe(["KERNEL32.dll", "libfoo.dll", "Qt6CoreAndroidEmu.dll"])
        self.source(pe)
        self.library("libfoo.dll")
        self.library("lib64/qt/lib/Qt6CoreAndroidEmu.dll")
        destination = fishtank.install(self.objs, self.engine)
        self.assertEqual(destination, self.engine / "fishtank.exe")
        self.assertEqual(destination.read_bytes(), pe)

    def test_missing_source_directory_names_the_expected_file(self):
        with self.assertRaisesRegex(fishtank.FishtankError, r"distribution-fishtank.*fishtank\.exe"):
            fishtank.install(self.objs, self.engine)

    def test_missing_exe_in_the_source_directory(self):
        (self.objs / "distribution-fishtank" / "fishtank").mkdir(parents=True)
        with self.assertRaises(fishtank.FishtankError):
            fishtank.install(self.objs, self.engine)

    def test_missing_engine_directory(self):
        self.source(make_pe())
        with self.assertRaisesRegex(fishtank.FishtankError, "engine directory"):
            fishtank.install(self.objs, self.root / "nowhere")


def pe_stamped(code, stamp=0, checksum=0, debug_stamp=None):
    """A small PE carrying `code` after its image, with the given link-time stamps; with `debug_stamp` it also gets a
    debug directory entry (type CODEVIEW) carrying that stamp."""
    data = bytearray(make_pe(["KERNEL32.dll"]))
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    coff, optional = pe + 4, pe + 24
    struct.pack_into("<I", data, coff + 4, stamp)
    struct.pack_into("<I", data, optional + 64, checksum)
    if debug_stamp is not None:
        section = optional + 240
        virtual_size, virtual_address, raw_size, raw_pointer = struct.unpack_from("<IIII", data, section + 8)
        entry = raw_pointer + virtual_size
        struct.pack_into("<IIHHIIII", data, entry, 0, debug_stamp, 0, 0, 2, 0, 0, 0)
        struct.pack_into("<II", data, optional + 112 + 6 * 8, virtual_address + virtual_size, 28)
    return bytes(data) + code


class SameDlls(Workspace):
    """Window-only builds (build-sdk.ps1 -WindowOnly): the DLLs the new exe linked against must be the engine's code."""

    FOO, QT = pe_stamped(b"foo", 1), pe_stamped(b"qt", 1)

    def built(self, relative, data=b"library"):
        path = self.objs / "distribution-fishtank" / "fishtank" / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def setUp(self):
        super().setUp()
        self.pe = make_pe(["KERNEL32.dll", "libfoo.dll", "Qt6CoreAndroidEmu.dll"])
        self.source(self.pe)
        # the fresh distribution keeps every DLL at its root; the engine spreads them over lib64\ and lib64\qt\lib\
        self.built("libfoo.dll", self.FOO)
        self.built("Qt6CoreAndroidEmu.dll", self.QT)
        self.library("lib64/libfoo.dll", self.FOO)
        self.library("lib64/qt/lib/Qt6CoreAndroidEmu.dll", self.QT)

    def test_identical_dlls_install(self):
        destination = fishtank.install(self.objs, self.engine, require_same_dlls=True)
        self.assertEqual(destination.read_bytes(), self.pe)
        same = fishtank.check_same_dlls(self.objs / "distribution-fishtank" / "fishtank", self.engine)
        self.assertEqual(sorted(same), ["Qt6CoreAndroidEmu.dll", "libfoo.dll"])

    def test_a_relink_of_the_same_code_passes(self):
        """Only the link-time stamps differ (COFF TimeDateStamp, CheckSum, debug directory TimeDateStamp): the same
        code. Seen on the first real window-only build, where configuring again relinked three DLLs."""
        self.built("libfoo.dll", pe_stamped(b"foo", 0x6762A1B0, 0x1234, debug_stamp=0x6762A1B0))
        self.library("lib64/libfoo.dll", pe_stamped(b"foo", 0x675F0001, 0x4321, debug_stamp=0x675F0001))
        fishtank.install(self.objs, self.engine, require_same_dlls=True)
        self.assertEqual(fishtank.pe_identity(self.engine / "lib64/libfoo.dll"),
                         fishtank.pe_identity(self.objs / "distribution-fishtank/fishtank/libfoo.dll"))
        # anything else that differs is still a different DLL
        self.library("lib64/libfoo.dll", pe_stamped(b"fo0", 0x675F0001, 0x4321, debug_stamp=0x675F0001))
        with self.assertRaisesRegex(fishtank.FishtankError, r"libfoo\.dll"):
            fishtank.install(self.objs, self.engine, require_same_dlls=True)

    def test_a_different_dll_stops_before_copying(self):
        self.library("lib64/qt/lib/Qt6CoreAndroidEmu.dll", pe_stamped(b"older qt", 1))
        with self.assertRaisesRegex(fishtank.FishtankError, r"Qt6CoreAndroidEmu\.dll") as caught:
            fishtank.install(self.objs, self.engine, require_same_dlls=True)
        self.assertNotIn("libfoo.dll", str(caught.exception))
        self.assertFalse((self.engine / "fishtank.exe").exists())

    def test_a_dll_that_is_not_a_pe_stops(self):
        self.library("lib64/libfoo.dll", b"not a PE")
        with self.assertRaisesRegex(fishtank.FishtankError, "not a PE"):
            fishtank.install(self.objs, self.engine, require_same_dlls=True)

    def test_a_dll_missing_from_either_side_stops(self):
        (self.objs / "distribution-fishtank" / "fishtank" / "libfoo.dll").unlink()
        with self.assertRaisesRegex(fishtank.FishtankError, "libfoo.dll"):
            fishtank.install(self.objs, self.engine, require_same_dlls=True)
        self.built("libfoo.dll", self.FOO)
        (self.engine / "lib64/libfoo.dll").unlink()
        with self.assertRaisesRegex(fishtank.FishtankError, "libfoo.dll"):
            fishtank.install(self.objs, self.engine, require_same_dlls=True)

    def test_without_the_flag_only_presence_counts(self):
        self.library("lib64/libfoo.dll", pe_stamped(b"other", 1))
        fishtank.install(self.objs, self.engine)
        self.assertEqual(fishtank.main(["install", "--objs", str(self.objs), "--engine", str(self.engine),
                                        "--require-same-dlls"]), 1)

class BuildOnlyFishtank(Workspace):
    """fishtank.py build runs the source tree's own two fishtank commands with its build environment (stand-ins)."""

    def fake_tree(self, produce=True):
        aosp = self.root / "aosp"
        python = aosp / "external/qemu/android/build/python/aemu"
        (python / "tasks").mkdir(parents=True)
        (python / "process").mkdir(parents=True)
        for package in (python, python / "tasks", python / "process"):
            (package / "__init__.py").write_text("", encoding="utf-8")
        (python / "tasks/compile.py").write_text(
            "class CompileTask:\n"
            "    def __init__(self, aosp, destination, target):\n"
            "        self.env = {'FAKE_ENV': str(target)}\n"
            "        self.cmake_cmd_fishtank_build = ['cmake', '--build', destination, '--target', 'fishtank']\n"
            "        self.cmake_cmd_fishtank = ['cmake', '--install', destination, '--component', 'fishtank']\n",
            encoding="utf-8")
        (python / "process/command.py").write_text(
            "import json, os, pathlib\n"
            f"LOG = pathlib.Path({str(self.root / 'commands.jsonl')!r})\n"
            f"PRODUCE = {produce!r}\n"
            "class Command:\n"
            "    def __init__(self, cmd):\n"
            "        self.cmd = [str(c) for c in cmd]\n"
            "        self.env = {}\n"
            "    def with_environment(self, env):\n"
            "        self.env = dict(env)\n"
            "        return self\n"
            "    def run(self):\n"
            "        with LOG.open('a') as f:\n"
            "            f.write(json.dumps({'cmd': self.cmd, 'env': self.env}) + '\\n')\n"
            "        if PRODUCE and '--install' in self.cmd:\n"
            "            out = pathlib.Path(self.cmd[2]) / 'distribution-fishtank' / 'fishtank'\n"
            "            out.mkdir(parents=True, exist_ok=True)\n"
            "            (out / 'fishtank.exe').write_bytes(b'MZ')\n",
            encoding="utf-8")
        return aosp

    def tearDown(self):
        for name in [n for n in sys.modules if n == "aemu" or n.startswith("aemu.")]:
            del sys.modules[name]
        while sys.path and sys.path[0].endswith("python") and "aosp" in sys.path[0]:
            sys.path.pop(0)
        super().tearDown()

    def test_runs_only_the_fishtank_commands(self):
        import json
        aosp = self.fake_tree()
        exe = fishtank.build(aosp, self.objs)
        self.assertEqual(exe, self.objs / "distribution-fishtank" / "fishtank" / "fishtank.exe")
        runs = [json.loads(line) for line in (self.root / "commands.jsonl").read_text().splitlines()]
        self.assertEqual([r["cmd"][1] for r in runs], ["--build", "--install"])
        self.assertEqual(runs[0]["cmd"][-1], "fishtank")
        self.assertTrue(all(r["env"] == {"FAKE_ENV": "windows"} for r in runs))

    def test_missing_output_or_tree_stops(self):
        with self.assertRaisesRegex(fishtank.FishtankError, "not an emulator source tree"):
            fishtank.build(self.root / "nowhere", self.objs)
        aosp = self.fake_tree(produce=False)
        with self.assertRaisesRegex(fishtank.FishtankError, "is missing"):
            fishtank.build(aosp, self.objs)


class Dependencies(Workspace):
    def exe(self, *imports):
        path = self.root / "fishtank.exe"
        path.write_bytes(make_pe(imports))
        return path

    def test_a_library_in_each_search_directory(self):
        exe = self.exe("libfoo.dll")
        for relative in ("libfoo.dll", "lib64/libfoo.dll", "lib64/qt/lib/libfoo.dll"):
            with self.subTest(relative=relative):
                for old in self.engine.rglob("libfoo.dll"):
                    old.unlink()
                self.library(relative)
                self.assertIn("libfoo.dll", fishtank.check_dependencies(exe, self.engine))

    def test_missing_libraries_are_all_listed(self):
        exe = self.exe("KERNEL32.dll", "liba.dll", "USER32.dll", "libb.dll")
        with self.assertRaises(fishtank.FishtankError) as caught:
            fishtank.check_dependencies(exe, self.engine)
        message = str(caught.exception)
        self.assertIn("liba.dll", message)
        self.assertIn("libb.dll", message)
        self.assertNotIn("KERNEL32.dll", message)
        self.assertNotIn("USER32.dll", message)

    def test_system_libraries_are_ignored(self):
        exe = self.exe(*sorted(fishtank.SYSTEM_DLLS), "api-ms-win-crt-runtime-l1-1-0.dll")
        self.assertEqual(fishtank.check_dependencies(exe, self.engine), {})

    def test_names_match_case_insensitively(self):
        exe = self.exe("LIBFOO.DLL")
        self.library("libfoo.dll")
        self.assertIn("LIBFOO.DLL", fishtank.check_dependencies(exe, self.engine))

    def test_subdirectories_are_not_searched(self):
        exe = self.exe("libfoo.dll")
        self.library("lib64/gles_angle/libfoo.dll")
        with self.assertRaises(fishtank.FishtankError):
            fishtank.check_dependencies(exe, self.engine)


if __name__ == "__main__":
    unittest.main()
