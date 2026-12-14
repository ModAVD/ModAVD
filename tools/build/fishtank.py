"""Put the classic engine's fishtank window program into an SDK tree and check its DLL imports.

build-sdk.ps1 calls this after robocopy has copied objs\\distribution\\emulator into
sdk-<Build>\\emulator. The classic engine also builds objs\\distribution-fishtank\\fishtank\\,
but only fishtank.exe goes into the product: the engine tree already carries the same Qt and
runtime libraries, and the manager sets the DLL search path when it starts the program.

The import check reads fishtank.exe's PE import table (regular and delay-load). Every import
that is not a Windows system library must be found in the engine tree at its root, under
lib64\\ or under lib64\\qt\\lib\\; anything else stops the build with the list of missing DLLs.
"""
import argparse
from pathlib import Path
import shutil
import struct
import sys

EXE = "fishtank.exe"
DIST = ("distribution-fishtank", "fishtank")
SEARCH_DIRS = ((), ("lib64",), ("lib64", "qt", "lib"))

# Windows system DLLs that fishtank.exe imports directly (ref\\fishtank-imports.txt). Any
# other import must be in the engine tree. Names are compared case-insensitively, as the
# Windows loader does.
SYSTEM_DLLS = frozenset(name.casefold() for name in (
    "ADVAPI32.dll", "bcrypt.dll", "CRYPT32.dll", "d3d9.dll", "dxgi.dll",
    "IPHLPAPI.DLL", "KERNEL32.dll", "MFPlat.DLL", "ole32.dll", "RPCRT4.dll",
    "Secur32.dll", "SHELL32.dll", "SHLWAPI.dll", "USER32.dll", "WS2_32.dll",
))
SYSTEM_PREFIXES = ("api-ms-win-",)


class FishtankError(RuntimeError):
    """A missing build output, an unreadable PE file or an unresolved import."""


def is_system(name):
    """Whether `name` is a Windows system library, not something the engine tree must carry."""
    low = name.casefold()
    return low in SYSTEM_DLLS or low.startswith(SYSTEM_PREFIXES)


def _u16(data, offset):
    return struct.unpack_from("<H", data, offset)[0]


def _u32(data, offset):
    return struct.unpack_from("<I", data, offset)[0]


def pe_imports(path):
    """The DLL names in the PE import table and delay-load import table of `path`, in order."""
    path = Path(path)
    data = path.read_bytes()
    try:
        if data[:2] != b"MZ":
            raise FishtankError(f"not a PE file (no MZ header): {path}")
        pe = _u32(data, 0x3C)
        if data[pe:pe + 4] != b"PE\0\0":
            raise FishtankError(f"not a PE file (no PE signature): {path}")
        coff = pe + 4
        sections_count = _u16(data, coff + 2)
        optional_size = _u16(data, coff + 16)
        optional = coff + 20
        magic = _u16(data, optional)
        if magic == 0x10B:        # PE32
            directories = optional + 96
            directories_count = _u32(data, optional + 92)
        elif magic == 0x20B:      # PE32+
            directories = optional + 112
            directories_count = _u32(data, optional + 108)
        else:
            raise FishtankError(f"unknown PE optional header magic 0x{magic:x}: {path}")
        sections = []
        for index in range(sections_count):
            header = optional + optional_size + index * 40
            virtual_size = _u32(data, header + 8)
            virtual_address = _u32(data, header + 12)
            raw_size = _u32(data, header + 16)
            raw_pointer = _u32(data, header + 20)
            sections.append((virtual_address, virtual_size, raw_size, raw_pointer))

        def offset(rva):
            for virtual_address, virtual_size, raw_size, raw_pointer in sections:
                if virtual_address <= rva < virtual_address + max(virtual_size, raw_size):
                    delta = rva - virtual_address
                    if delta >= raw_size:
                        raise FishtankError(f"RVA 0x{rva:x} points at uninitialized data: {path}")
                    return raw_pointer + delta
            raise FishtankError(f"RVA 0x{rva:x} is not in any section: {path}")

        names = []

        def add(name_rva):
            start = offset(name_rva)
            end = data.index(b"\0", start)
            name = data[start:end].decode("ascii", "replace")
            if name and name not in names:
                names.append(name)

        def descriptors(rva, size, name_offset):
            if not rva:
                return
            position = offset(rva)
            for _ in range(4096):
                entry = data[position:position + size]
                if len(entry) < size:
                    raise FishtankError(f"truncated import descriptor: {path}")
                fields = struct.unpack(f"<{size // 4}I", entry)
                if not any(fields):
                    return
                if fields[name_offset]:
                    add(fields[name_offset])
                position += size
            raise FishtankError(f"unterminated import descriptor table: {path}")

        if directories_count > 1:
            descriptors(_u32(data, directories + 1 * 8), 20, 3)
        if directories_count > 13:
            descriptors(_u32(data, directories + 13 * 8), 32, 1)
    except (struct.error, ValueError, IndexError) as error:
        raise FishtankError(f"cannot read the PE import table of {path}: {error}") from error
    return names


def check_dependencies(exe, engine):
    """Check every non-system import of `exe` against `engine`'s root, lib64\\ and lib64\\qt\\lib\\.

    Returns {import name: file that satisfies it} and raises FishtankError listing every
    import that cannot be found."""
    engine = Path(engine)
    available = {}
    for parts in SEARCH_DIRS:
        folder = engine.joinpath(*parts)
        if folder.is_dir():
            for entry in sorted(folder.iterdir()):
                if entry.is_file():
                    available.setdefault(entry.name.casefold(), entry)
    found = {}
    missing = []
    for name in pe_imports(exe):
        if is_system(name):
            continue
        path = available.get(name.casefold())
        if path is None:
            missing.append(name)
        else:
            found[name] = path
    if missing:
        raise FishtankError(
            "fishtank.exe imports DLLs that the engine tree does not have at its root, "
            "lib64\\ or lib64\\qt\\lib\\:\n  " + "\n  ".join(missing) + f"\nengine: {engine}")
    return found


def install(objs, engine):
    """Copy <objs>\\distribution-fishtank\\fishtank\\fishtank.exe to <engine>\\fishtank.exe and check it."""
    source = Path(objs).joinpath(*DIST, EXE)
    if not source.is_file():
        raise FishtankError(
            f"the classic engine's window program is missing: {source}\n"
            "The engine build did not produce distribution-fishtank/fishtank/fishtank.exe; "
            "fix the classic engine build before assembling the SDK.")
    engine = Path(engine)
    if not engine.is_dir():
        raise FishtankError(f"the product's engine directory does not exist: {engine}")
    destination = engine / EXE
    shutil.copy2(source, destination)
    found = check_dependencies(destination, engine)
    print(f"fishtank.exe: {source.stat().st_size} bytes -> {destination}")
    for name, path in sorted(found.items()):
        print(f"  {name} -> {path.relative_to(engine)}")
    return destination


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("install", help="copy fishtank.exe into the engine tree and check its imports")
    command.add_argument("--objs", required=True, type=Path, help="the source tree's objs directory")
    command.add_argument("--engine", required=True, type=Path, help="the product's emulator directory")
    args = parser.parse_args(argv)
    try:
        install(args.objs, args.engine)
    except FishtankError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
