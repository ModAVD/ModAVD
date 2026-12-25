"""Install a verified, freshly extracted Linux desktop bundle in place."""

import argparse
import contextlib
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import sys
import tarfile
import tempfile
import time

MANIFEST = "modavd-manifest.json"
# Never derive writable paths from the manifest. Keep the root inode and all user state.
DIRECTORIES = ("ui/flutter", "ui/fishtank", "LICENSES")
FILES = ("modavd", "modavd-gui", "install-desktop.sh", "update.sh", "update.py", "README.txt", "LICENSE", "NOTICE")
UNITS = FILES + DIRECTORIES + (MANIFEST,)
FORMAT = "modavd-linux-desktop-v1"


def inventory(root):
    files = {}

    def record(path):
        name = path.relative_to(root).as_posix()
        mode = path.lstat().st_mode
        if stat.S_ISREG(mode):
            with path.open("rb") as stream:
                checksum = hashlib.sha256()
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    checksum.update(block)
            files[name] = {"sha256": checksum.hexdigest(), "executable": bool(mode & 0o100)}
        elif stat.S_ISLNK(mode) and name.startswith("ui/fishtank/lib64/"):
            link = os.readlink(path)
            if "/" in link or not stat.S_ISREG((path.parent / link).lstat().st_mode):
                raise ValueError(f"无效库链接：{name}")
            files[name] = {"link": link}
        else:
            raise ValueError(f"程序目录中存在特殊文件或链接：{name}")

    def walk(path):
        with os.scandir(path) as entries:
            for entry in entries:
                if entry.is_dir(follow_symlinks=False):
                    walk(Path(entry.path))
                else:
                    record(Path(entry.path))

    if (root / "ui").is_symlink():
        raise ValueError("ui 不能是符号链接")
    for name in FILES:
        record(root / name)
    for name in DIRECTORIES:
        if not stat.S_ISDIR((root / name).lstat().st_mode):
            raise ValueError(f"无效程序目录：{name}")
        walk(root / name)
    return files


def verify(root):
    manifest = root / MANIFEST
    if not stat.S_ISREG(manifest.lstat().st_mode):
        raise ValueError("缺少 Linux 桌面包清单")
    data = json.loads(manifest.read_text(encoding="utf-8"))
    if (not isinstance(data, dict) or data.get("platform") != "linux-x64" or data.get("format") != FORMAT
            or not isinstance(data.get("version"), str)
            or not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", data["version"])):
        raise ValueError("请选择带更新清单的 ModAVD Linux x64 桌面包")
    if inventory(root) != data.get("files"):
        raise ValueError("程序文件不完整或已修改，请核对安装目录和下载的压缩包")
    return tuple(map(int, data["version"].split(".")))


@contextlib.contextmanager
def locked(path, flags):
    fd = os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        if not flags & os.O_DIRECTORY and not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("无效管理器锁文件")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError("请先退出管理器，等待正在进行的更新结束") from error
        yield
    finally:
        os.close(fd)


def manager_lock(root):
    # FlutterUI internal/host/manager_identity_unix.go and cmd/modavd-gui/single.go.
    info = root.stat()
    key = hashlib.sha256(f"{info.st_dev}:{info.st_ino}".encode()).hexdigest()[:16]
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "ModAVD"
    if not cache.is_absolute():
        raise ValueError("需要绝对路径的缓存目录")
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    directory = cache.lstat()
    if not stat.S_ISDIR(directory.st_mode) or directory.st_uid != os.geteuid() or directory.st_mode & 0o077:
        raise ValueError("管理器缓存目录应为当前用户的私有目录（0700）")
    return locked(cache / f"ui-{key}.lock", os.O_CREAT | os.O_RDWR)


def lock_alive(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= 32:
            return True
        raw = os.read(fd, 33)
        if len(raw) != info.st_size or not os.path.samestat(info, path.lstat()):
            return True
    except OSError:
        return True
    finally:
        os.close(fd)
    digits = raw.rstrip(b"\0\r\n \t")
    if not digits.isdigit():
        return True
    pid = int(digits)
    if not 0 < pid <= 0x7fffffff:
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def check_idle(root):
    avd = root / "avd"
    if os.path.lexists(avd):
        for instance in avd.iterdir():
            if instance.match("mas_*.avd") and lock_alive(instance / "hardware-qemu.ini.lock"):
                raise ValueError(f"请先确认实例已经关机：{instance.name}")
    running = {str(root / path) for path in (
        "modavd", "modavd-gui", "ui/flutter/modavd_fluent", "ui/fishtank/fishtank",
        "sdk/emulator/engine-next/emulator", "sdk/emulator/engine-next/bin/qemu-system-x86_64",
    )}
    for proc in Path("/proc").iterdir():
        if proc.name.isdigit():
            try:
                exe = os.readlink(proc / "exe")
            except (FileNotFoundError, PermissionError, ProcessLookupError):
                continue
            if exe.removesuffix(" (deleted)") in running:
                raise ValueError(f"请先退出本目录的 {Path(exe).name}（PID {proc.name}）")


def recovery_instructions(work):
    return (f"正在更新 ModAVD，请等待更新程序退出。若更新中断，请保留以下目录：{work}\n"
            "请勿启动管理器或再次更新。先备份整个安装目录（包括隐藏目录）。\n"
            "排除磁盘空间或权限问题后，将上述目录中 old 下仍有的文件和目录按相对路径"
            "放回安装目录。若有同名项，先移走，不要合并目录。\n"
            "不要用 new 中的文件覆盖旧版。无法确认时，请保留备份并联系维护者。\n")


def install(source, target, *, private_stage=False):
    source, target = source.resolve(strict=True), target.resolve(strict=True)
    if private_stage:
        if source.parent != target or not source.name.startswith(".modavd-download-"):
            raise ValueError("无效的临时目录")
    elif target in (source, *source.parents) or source in target.parents:
        raise ValueError("请把新版解压到旧目录以外的新目录")
    if target.stat().st_uid != os.geteuid():
        raise ValueError("请用旧安装目录的所有者执行更新")
    with locked(target, os.O_RDONLY | os.O_DIRECTORY), manager_lock(target):
        check_idle(target)
        previous = verify(target)
        version = verify(source)
        if version <= previous:
            raise ValueError("新版版本号必须高于已安装版本")
        work = Path(tempfile.mkdtemp(prefix=".modavd-update-", dir=target))
        backup, stage = work / "old", work / "new"
        note = None
        try:
            for name in UNITS:
                (backup / name).parent.mkdir(parents=True, exist_ok=True)
                (stage / name).parent.mkdir(parents=True, exist_ok=True)
                if private_stage:
                    (source / name).rename(stage / name)
                elif name in DIRECTORIES:
                    shutil.copytree(source / name, stage / name, symlinks=True)
                else:
                    shutil.copy(source / name, stage / name)
            if verify(stage) != version:
                raise ValueError("更新期间源包发生变化")
            check_idle(target)
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=target, prefix="RECOVERY-",
                                             suffix=".txt", delete=False) as out:
                note = Path(out.name)
                out.write(recovery_instructions(work))
                out.flush()
                os.fsync(out.fileno())
            for name in UNITS:
                (target / name).rename(backup / name)
                (stage / name).rename(target / name)
            if verify(target) != version:
                raise ValueError("更新后版本校验失败")
            note.unlink()
        except BaseException:
            # Never discard the only remaining copy if the filesystem also fails on recovery.
            try:
                # A signal can interrupt Python immediately after a successful rename.
                # The backup itself records what moved, even in that interval.
                for name in reversed(UNITS):
                    try:
                        (backup / name).lstat()
                    except FileNotFoundError:
                        continue
                    if not os.path.lexists(stage / name):
                        (target / name).rename(stage / name)
                    (backup / name).rename(target / name)
            except BaseException as error:
                raise RuntimeError(f"回滚未完成，请保留以下目录恢复程序：{work}") from error
            if note is not None:
                note.unlink(missing_ok=True)
            shutil.rmtree(work)
            raise
        shutil.rmtree(work)
        return ".".join(map(str, version))


def unpack_download(stream, dest, version, digest):
    if sys.version_info < (3, 11):
        raise ValueError("Python 3.11+ required")
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("无效版本号")
    stream.seek(0)
    if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
        raise ValueError("SHA-256 校验失败")
    stream.seek(0)
    base = f"ModAVD-{version}-linux-x64"
    total = 0
    links = []
    with tarfile.open(fileobj=stream, mode="r|gz") as archive:
        for index, entry in enumerate(archive):
            total += entry.size
            if index >= 10000 or total > 1024**3 or entry.size < 0 or entry.issparse():
                raise ValueError("压缩包超出限制")
            if entry.name == base and entry.isdir():
                continue
            prefix, _, name = entry.name.partition("/")
            if (prefix != base or any(not p or p.startswith(".") for p in name.split("/"))
                    or "\\" in name or any(ord(c) < 32 for c in name)
                    or not (name in UNITS or name.startswith(tuple(d + "/" for d in DIRECTORIES))
                            or (entry.isdir() and name in ("ui", "sdk")))):
                raise ValueError("压缩包内路径无效")
            path = dest / name
            if entry.isdir():
                path.mkdir(parents=True, exist_ok=True)
            elif entry.isfile():
                path.parent.mkdir(parents=True, exist_ok=True)
                with archive.extractfile(entry) as src, path.open("xb") as out:
                    shutil.copyfileobj(src, out)
                path.chmod(0o755 if entry.mode & 0o100 else 0o644)
            elif (entry.issym() and name.startswith("ui/fishtank/lib64/")
                  and re.fullmatch(r"[A-Za-z0-9_+-][A-Za-z0-9_+.-]*", entry.linkname)):
                links.append((path, entry.linkname))
            else:
                raise ValueError("不支持的压缩包条目")
    # No archive entry can be extracted through a link.
    for path, link in links:
        path.symlink_to(link)
    parsed = verify(dest)
    if ".".join(map(str, parsed)) != version:
        raise ValueError("压缩包与发布版本不符")
    return parsed


def wait_for_exit(target, parent):
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        if os.getppid() != parent:
            try:
                check_idle(target)
                return
            except ValueError:
                pass
        time.sleep(0.25)
    raise ValueError("等待管理器或实例退出超时，请手动更新")


def restart(target, args, error):
    # FlutterUI internal/update/handoff.go reads this once on restart.
    token = secrets.token_hex(16)
    folder = target / ".update/manager-results"
    try:
        current = ".".join(map(str, verify(target)))
        result = {"id": token, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                  "ok": not error, "updated": not error, "version": "v" + current,
                  "message": str(error) if error else "已更新到 " + current,
                  "error": {"code": "update_failed", "message": str(error), "advice": ""} if error else None}
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (folder / (token + ".json")).open("x", encoding="utf-8") as out:
            json.dump(result, out)
        args = [*args, "--update-handoff", token]
    except OSError:
        pass  # A failed notification must not prevent a restart.
    gui = str(target / "modavd-gui")
    with open(os.devnull, "r+b") as null:
        os.dup2(null.fileno(), 0)
        os.dup2(null.fileno(), 1)
    os.execv(gui, [gui, *args])


def handoff(target, stream, version, digest, args):
    parent = os.getppid()
    if len(args) < 2 or args[0] != "--root" or Path(args[1]).resolve() != target:
        raise ValueError("更新的安装目录不匹配")
    error = None
    with tempfile.TemporaryDirectory(prefix=".modavd-download-", dir=target) as temp:
        source = Path(temp)
        with stream:
            requested = unpack_download(stream, source, version, digest)
        if requested <= verify(target) or target.stat().st_uid != os.geteuid():
            raise ValueError("请核对已安装版本和目录所有者")
        print("ready", flush=True)
        if sys.stdin.readline() != "commit\n":
            return
        try:
            wait_for_exit(target, parent)
            install(source, target, private_stage=True)
        except (OSError, ValueError) as exc:
            error = exc
    restart(target, args, error)


def main():
    parser = argparse.ArgumentParser(prog="./update.sh", description="从新包更新旧的 Linux x64 安装目录")
    parser.add_argument("target", type=Path, help="旧安装目录（含 modavd-manifest.json）")
    if os.geteuid() == 0:
        parser.exit(1, "请用普通用户运行，不要用 sudo。\n")
    try:
        root = Path(__file__).resolve().parent
        if sys.argv[1:2] == ["--handoff"] and len(sys.argv) >= 6:
            return handoff(root, os.fdopen(3, "rb"), sys.argv[2], sys.argv[3], sys.argv[4:])
        version = install(root, parser.parse_args().target)
    except (OSError, RuntimeError, ValueError, tarfile.TarError, EOFError) as error:
        parser.exit(1, f"更新失败：{error}\n")
    print(f"已更新到 ModAVD {version}。请从原目录启动 ./modavd-gui。")


if __name__ == "__main__":
    main()
