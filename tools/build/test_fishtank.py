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
