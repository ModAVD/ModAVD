"""Put the classic engine's fishtank window program into an SDK tree and check its DLL imports.

build-sdk.ps1 calls this after robocopy has copied objs\\distribution\\emulator into
sdk-<Build>\\emulator. The classic engine also builds objs\\distribution-fishtank\\fishtank\\,
but only fishtank.exe goes into the product: the engine tree already carries the same Qt and
runtime libraries, and the manager sets the DLL search path when it starts the program.

The import check reads fishtank.exe's PE import table (regular and delay-load). Every import
that is not a Windows system library must be found in the engine tree at its root, under
lib64\\ or under lib64\\qt\\lib\\; anything else stops the build with the list of missing DLLs.

A window-only build (build-sdk.ps1 -WindowOnly, --require-same-dlls) puts the new fishtank.exe into a
copy of an earlier engine tree; there every imported DLL must also be the same code (byte-identical apart from link-time stamps) as the one the
build linked against (check_same_dlls).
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
    "ADVAPI32.dll", "bcrypt.dll", "CRYPT32.dll", "d3d9.dll", "dxgi.dll", "GDI32.dll",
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


def _sha256(path):
    import hashlib
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def pe_identity(path):
    """SHA-256 of a PE file with its link-time stamps zeroed: the COFF header's TimeDateStamp, the optional header's
    CheckSum and every debug directory entry's TimeDateStamp. A relink of unchanged code (lld-link without /Brepro)
    only changes these, so two DLLs with the same identity are the same code. Found on the first real window-only
    build: configuring again relinked three libandroid-emu-* DLLs whose bytes differed only there."""
    path = Path(path)
    data = bytearray(path.read_bytes())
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
        if magic == 0x10B:
            directories, directories_count = optional + 96, _u32(data, optional + 92)
        elif magic == 0x20B:
            directories, directories_count = optional + 112, _u32(data, optional + 108)
        else:
            raise FishtankError(f"unknown PE optional header magic 0x{magic:x}: {path}")
        struct.pack_into("<I", data, coff + 4, 0)          # TimeDateStamp
        struct.pack_into("<I", data, optional + 64, 0)     # CheckSum
        if directories_count > 6:
            rva, size = struct.unpack_from("<II", data, directories + 6 * 8)
            if rva and size:
                position = None
                for index in range(sections_count):
                    header = optional + optional_size + index * 40
                    virtual_size, virtual_address, raw_size, raw_pointer = struct.unpack_from("<IIII", data, header + 8)
                    if virtual_address <= rva < virtual_address + max(virtual_size, raw_size):
                        position = raw_pointer + rva - virtual_address
                        break
                if position is None:
                    raise FishtankError(f"debug directory RVA 0x{rva:x} is not in any section: {path}")
                for entry in range(size // 28):
                    struct.pack_into("<I", data, position + entry * 28 + 4, 0)   # entry TimeDateStamp
    except (struct.error, IndexError) as error:
        raise FishtankError(f"cannot read the PE headers of {path}: {error}") from error
    import hashlib
    return hashlib.sha256(bytes(data)).hexdigest()


def check_same_dlls(dist, engine):
    """A window-only build (build-sdk.ps1 -WindowOnly) ships only fishtank.exe and runs it against the DLLs of an
    engine tree built earlier (sdk-0.53.0). Every non-system DLL the new fishtank.exe imports must therefore be
    the same code (pe_identity: byte-identical apart from link-time stamps) in the fresh fishtank distribution `dist`
    (what it was linked against) and in `engine` (what it
    will load): a change to a shared library would otherwise ship an exe that does not match the DLLs next to it.

    Returns {import name: SHA-256} and raises FishtankError listing every DLL that is missing or differs."""
    dist, engine = Path(dist), Path(engine)
    built = check_dependencies(dist / EXE, dist)
    shipped = check_dependencies(dist / EXE, engine)
    same, differ = {}, []
    for name in sorted(built):
        # the same code relinked differs only in its link-time stamps (pe_identity)
        a, b = pe_identity(built[name]), pe_identity(shipped[name])
        if a == b:
            same[name] = a
        else:
            differ.append(f"{name}: built {a[:12]} ({built[name].relative_to(dist)}), "
                          f"engine {b[:12]} ({shipped[name].relative_to(engine)})")
    if differ:
        raise FishtankError(
            "the new fishtank.exe was linked against DLLs that differ from the engine tree it would run with; "
            "a window-only build cannot ship it (the change touched a shared library: rebuild the classic engine, "
            "or keep the change out of the shared libraries):\n  " + "\n  ".join(differ) + f"\nengine: {engine}")
    return same


def install(objs, engine, require_same_dlls=False):
    """Copy <objs>\\distribution-fishtank\\fishtank\\fishtank.exe to <engine>\\fishtank.exe and check it.
    With `require_same_dlls` (window-only builds) the DLLs it imports must also be the same code as the engine's
    (check_same_dlls), checked before anything is copied."""
    source = Path(objs).joinpath(*DIST, EXE)
    if not source.is_file():
        raise FishtankError(
            f"the classic engine's window program is missing: {source}\n"
            "The engine build did not produce distribution-fishtank/fishtank/fishtank.exe; "
            "fix the classic engine build before assembling the SDK.")
    engine = Path(engine)
    if not engine.is_dir():
        raise FishtankError(f"the product's engine directory does not exist: {engine}")
    if require_same_dlls:
        same = check_same_dlls(source.parent, engine)
        print(f"fishtank.exe: {len(same)} imported DLLs identical to the engine tree's")
    destination = engine / EXE
    shutil.copy2(source, destination)
    found = check_dependencies(destination, engine)
    print(f"fishtank.exe: {source.stat().st_size} bytes -> {destination}")
    for name, path in sorted(found.items()):
        print(f"  {name} -> {path.relative_to(engine)}")
    return destination


def build(aosp, objs, target="windows"):
    """Build and install only the fishtank target into <objs>\\distribution-fishtank (build-sdk.ps1 -WindowOnly, after
    cmake.py has configured <objs> with every compile task disabled). Runs the two commands the source tree's own
    CompileTask runs for the window program, with the build environment it sets up (Visual Studio, PATH), instead of
    the whole `install` target."""
    root = Path(aosp) / "external" / "qemu" / "android" / "build" / "python"
    if not (root / "aemu").is_dir():
        raise FishtankError(f"not an emulator source tree (no {root / 'aemu'})")
    sys.path.insert(0, str(root))
    import logging
    from aemu.process.command import Command
    from aemu.tasks.compile import CompileTask
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    task = CompileTask(Path(aosp), Path(objs), target)
    for cmd in (task.cmake_cmd_fishtank_build, task.cmake_cmd_fishtank):
        Command(cmd).with_environment(task.env).run()
    exe = Path(objs).joinpath(*DIST, EXE)
    if not exe.is_file():
        raise FishtankError(f"the fishtank target built, but {exe} is missing")
    return exe


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("build", help="build and install only the fishtank target (window-only builds)")
    command.add_argument("--aosp", required=True, type=Path, help="the emulator source tree (repo checkout root)")
    command.add_argument("--objs", required=True, type=Path, help="its configured objs directory")
    command = commands.add_parser("install", help="copy fishtank.exe into the engine tree and check its imports")
    command.add_argument("--objs", required=True, type=Path, help="the source tree's objs directory")
    command.add_argument("--engine", required=True, type=Path, help="the product's emulator directory")
    command.add_argument("--require-same-dlls", action="store_true",
                         help="window-only build: the imported DLLs must be the same code as the engine tree's (link-time stamps aside)")
    args = parser.parse_args(argv)
    try:
        if args.command == "build":
            print(f"fishtank.exe built: {build(args.aosp, args.objs)}")
            return 0
        install(args.objs, args.engine, args.require_same_dlls)
    except FishtankError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
