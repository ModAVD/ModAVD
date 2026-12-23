# Checks that a stdio character device does not keep a processor core busy when standard input is at its end.
#
#   python stdin_eof.py <path of qemu-system-x86_64.exe> [--plugins <folder of goldfish.dll>] [--work <folder>] [--seconds <n>]
#
# Starts QEMU without a machine, a display or a window, once per kind of standard input, and measures the processor time
# of the process.  Also checks that a monitor on standard input and output answers, and that the device can be removed.
# The console cases run in a copy of this script that has a console of its own, without a window.
# Exits with 0 only if every case passes.  Ends only the processes that it started.
# The engine loads its plug-in at start; it is taken from ../lib/qemu next to the program unless --plugins names another folder.
# Temporary files go to --work, "work" next to this script by default.
import argparse, contextlib, ctypes, json, msvcrt, os, queue, socket, subprocess, sys, threading, time
from ctypes import wintypes
from pathlib import Path

LIMIT = 0.1  # of one core
BASE = ['-machine', 'none', '-nodefaults', '-display', 'none']

kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
ws2_32 = ctypes.WinDLL('ws2_32', use_last_error=True)
HANDLE, DWORD = wintypes.HANDLE, wintypes.DWORD
kernel32.GetProcessTimes.argtypes = [HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
kernel32.CreateNamedPipeW.argtypes = [wintypes.LPCWSTR] + [DWORD] * 6 + [ctypes.c_void_p]
kernel32.CreateNamedPipeW.restype = HANDLE
kernel32.CreateFileW.argtypes = [wintypes.LPCWSTR, DWORD, DWORD, ctypes.c_void_p, DWORD, DWORD, HANDLE]
kernel32.CreateFileW.restype = HANDLE
kernel32.WriteFile.argtypes = [HANDLE, ctypes.c_char_p, DWORD, ctypes.POINTER(DWORD), ctypes.c_void_p]
kernel32.CloseHandle.argtypes = [HANDLE]


class KeyEvent(ctypes.Structure):
    _fields_ = [('down', wintypes.BOOL), ('repeat', wintypes.WORD), ('key', wintypes.WORD), ('scan', wintypes.WORD),
                ('char', wintypes.WCHAR), ('state', DWORD)]


class InputRecord(ctypes.Structure):
    _fields_ = [('type', wintypes.WORD), ('event', KeyEvent)]


kernel32.WriteConsoleInputW.argtypes = [HANDLE, ctypes.POINTER(InputRecord), DWORD, ctypes.POINTER(DWORD)]
ws2_32.WSASocketW.argtypes = [ctypes.c_int] * 3 + [ctypes.c_void_p, ctypes.c_uint, DWORD]
ws2_32.WSASocketW.restype = ctypes.c_void_p


class Failed(Exception):
    pass


class Qemu:
    """One QEMU process whose output is read in the background."""

    def __init__(self, args, stdin):
        self.process = subprocess.Popen([str(exe)] + BASE + args, cwd=exe.parent, env=env, stdin=stdin, bufsize=0,
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                        creationflags=0 if options.console else subprocess.CREATE_NO_WINDOW)
        self.output, self.chunks = b'', queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        while chunk := self.process.stdout.read(4096):
            self.chunks.put(chunk)
        self.chunks.put(b'')

    def __enter__(self):
        return self

    def __exit__(self, *_):
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait()

    def expect(self, text, timeout=10):
        """Waits for @text in the output that no earlier call has passed, and returns what came before it."""
        end = time.monotonic() + timeout
        while text not in self.output:
            try:
                chunk = self.chunks.get(timeout=max(0, end - time.monotonic()))
            except queue.Empty:
                chunk = b''
            if not chunk:
                raise Failed(f'no {text!r} in the output: {self.output[-400:]!r}')
            self.output += chunk
        before, self.output = self.output.split(text, 1)
        return before

    def cpu(self):
        times = [wintypes.FILETIME() for _ in range(4)]
        if not kernel32.GetProcessTimes(int(self.process._handle), *(ctypes.byref(t) for t in times)):
            raise ctypes.WinError(ctypes.get_last_error())
        return sum((t.dwHighDateTime << 32 | t.dwLowDateTime) / 1e7 for t in times[2:])

    def load(self):
        """Returns the share of one core that the process uses after its start."""
        time.sleep(1)
        cpu, begin = self.cpu(), time.monotonic()
        time.sleep(options.seconds)
        used = (self.cpu() - cpu) / (time.monotonic() - begin)
        if self.process.poll() is not None:
            raise Failed(f'QEMU has ended with {self.process.returncode}: {self.drain()!r}')
        # A program that hangs in its crash handler uses no processor time either.
        if b'*** SIG' in self.drain():
            raise Failed(f'QEMU has crashed: {self.output!r}')
        if used > LIMIT:
            raise Failed(f'{used:.0%} of a core')
        return f'{used:.0%} of a core'

    def drain(self):
        while not self.chunks.empty():
            self.output += self.chunks.get()
        return self.output[-400:]


def file_with(data):
    path = work / f'stdin-{len(data)}.bin'
    path.write_bytes(data)
    return open(path, 'rb')


def message_pipe():
    """Returns the writing end as a handle and the reading end as a file descriptor of a pipe that delivers empty writes."""
    name = rf'\\.\pipe\stdin-eof-{os.getpid()}'
    server = kernel32.CreateNamedPipeW(name, 2, 4, 1, 4096, 4096, 0, None)  # outbound, messages
    client = kernel32.CreateFileW(name, 0x80000000, 0, None, 3, 0, None)
    if HANDLE(-1).value in (server, client):
        raise ctypes.WinError(ctypes.get_last_error())
    return server, msvcrt.open_osfhandle(client, os.O_RDONLY)


def write_pipe(handle, data):
    if not kernel32.WriteFile(handle, data, len(data), ctypes.byref(DWORD()), None):
        raise ctypes.WinError(ctypes.get_last_error())


def null_device():
    with Qemu(['-serial', 'stdio'], subprocess.DEVNULL) as q:
        return q.load()


def empty_file():
    with file_with(b'') as f, Qemu(['-serial', 'stdio'], f) as q:
        return q.load()


def file_with_bytes():
    with file_with(b'some\r\nbytes\n') as f, Qemu(['-serial', 'stdio'], f) as q:
        return q.load()


def open_pipe():
    with Qemu(['-serial', 'stdio'], subprocess.PIPE) as q:
        return q.load()


def closed_pipe():
    with Qemu(['-serial', 'stdio'], subprocess.PIPE) as q:
        q.process.stdin.close()
        return q.load()


def closed_socket():
    # Sockets of Python are for overlapped I/O, which standard input cannot be
    raw = ws2_32.WSASocketW(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, None, 0, 0)
    with socket.create_server(('127.0.0.1', 0)) as listener, \
            socket.socket(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, fileno=raw) as s:
        s.connect(listener.getsockname())
        listener.accept()[0].close()
        with Qemu(['-serial', 'stdio'], msvcrt.open_osfhandle(s.detach(), os.O_RDONLY)) as q:
            return q.load()


def prompt(q):
    """Waits for the first prompt of the monitor and returns the version from the greeting."""
    q.expect(b'QEMU ')
    version = q.expect(b' monitor')
    q.expect(b'(qemu) ')
    return version


def talk(q, write):
    version = prompt(q)
    write(b'info version\n')
    q.expect(version)
    q.expect(b'(qemu) ')
    load = q.load()
    write(b'quit\n')
    try:
        code = q.process.wait(15)
    except subprocess.TimeoutExpired:
        raise Failed('QEMU does not end after "quit"')
    if code:
        raise Failed(f'exit code {code} after "quit"')
    return 'answers and quits, ' + load


def monitor_on_pipe():
    with Qemu(['-monitor', 'stdio'], subprocess.PIPE) as q:
        return talk(q, q.process.stdin.write)


def monitor_after_empty_write():
    # The reader gets 0 bytes from the empty write between the others, and that is not the end
    server, client = message_pipe()
    with Qemu(['-monitor', 'stdio'], client) as q:
        os.close(client)

        def write(data):
            for part in (data[:4], b'', data[4:]):
                write_pipe(server, part)
                time.sleep(0.1)
        try:
            return talk(q, write)
        finally:
            kernel32.CloseHandle(server)


def monitor_from_file():
    # The answer comes after the last byte of the input.  Bytes that arrive before the monitor takes input are lost, hence
    # the empty lines.
    with file_with(b'\n\n\ninfo version\n') as f, Qemu(['-monitor', 'stdio'], f) as q:
        q.expect(prompt(q))
        return 'answers, ' + q.load()


def output_without_input():
    # The monitor is attached after the input has ended
    with Qemu(['-monitor', 'stdio'], subprocess.DEVNULL) as q:
        prompt(q)
        return 'output arrives, ' + q.load()


@contextlib.contextmanager
def with_qmp(args, stdin):
    """Starts QEMU with a QMP monitor on a socket, and yields it and a function that runs a command there."""
    with socket.create_server(('127.0.0.1', 0)) as listener:
        listener.settimeout(20)
        port = listener.getsockname()[1]
        with Qemu(args + ['-chardev', f'socket,id=qmp,host=127.0.0.1,port={port}', '-mon', 'chardev=qmp,mode=control'],
                  stdin) as q:
            connection = listener.accept()[0]
            connection.settimeout(10)
            with connection, connection.makefile('rwb', buffering=0) as qmp:
                def command(name, **arguments):
                    qmp.write(json.dumps({'execute': name, 'arguments': arguments}).encode() + b'\n')
                    while True:
                        reply = json.loads(qmp.readline())
                        if 'return' in reply:
                            return reply['return']
                        if 'error' in reply:
                            raise Failed(f'{name}: {reply["error"]}')
                qmp.readline()
                command('qmp_capabilities')
                yield q, command


def removed_device(stdin):
    # Removing the device closes the event that the main loop waits for
    with with_qmp(['-chardev', 'stdio,id=input'], stdin) as (q, command):
        time.sleep(0.5)
        command('chardev-remove', id='input')
        load = q.load()
        if [c['label'] for c in command('query-chardev')] != ['qmp']:
            raise Failed('the device is still there')
        return 'removed, ' + load


def press(console, data):
    for char in data.decode():
        for down in (True, False):
            event = InputRecord(1, KeyEvent(down, 1, 0, 0, char, 0))
            if not kernel32.WriteConsoleInputW(msvcrt.get_osfhandle(console), ctypes.byref(event), 1, ctypes.byref(DWORD())):
                raise ctypes.WinError(ctypes.get_last_error())


def monitor_on_console(console):
    with Qemu(['-monitor', 'stdio'], console) as q:
        return talk(q, lambda data: press(console, data))


def console_removed(console):
    # The console can be added again only if the main loop does not wait for it any more
    with with_qmp(['-chardev', 'stdio,id=input'], console) as (q, command):
        for _ in range(4):
            command('chardev-remove', id='input')
            press(console, b'keys')
            command('chardev-add', id='input', backend={'type': 'stdio', 'data': {}})
        command('chardev-remove', id='input')
        press(console, b'keys')
        return 'added again and removed, ' + q.load()


def console_in_use(console):
    # A second device cannot have the console, and the first one must keep it
    with with_qmp(['-monitor', 'stdio'], console) as (q, command):
        for _ in range(2):
            try:
                command('chardev-add', id='second', backend={'type': 'stdio', 'data': {}})
            except Failed:
                continue
            raise Failed('two devices read one console')
        return talk(q, lambda data: press(console, data))


CONSOLE_CASES = {
    'monitor on a console': monitor_on_console,
    'device on a console removed': console_removed,
    'second device on a console': console_in_use,
}


def on_console(name):
    """Runs one of the CONSOLE_CASES in a copy of this script, whose console has no window."""
    copy = subprocess.run([sys.executable, __file__, str(exe), '--plugins', env['ANDROID_EMULATOR_LIBRARY_DIR'],
                           '--work', str(work), '--seconds', str(options.seconds), '--console', name],
                          stdin=subprocess.DEVNULL, capture_output=True, text=True,
                          creationflags=subprocess.CREATE_NO_WINDOW)
    if copy.returncode:
        raise Failed((copy.stdout + copy.stderr).strip())
    return copy.stdout.strip()


CASES = {
    'null device': null_device,
    'empty file': empty_file,
    'file with some bytes': file_with_bytes,
    'pipe that stays open': open_pipe,
    'pipe that is closed': closed_pipe,
    'socket whose other end is closed': closed_socket,
    'monitor on a pipe': monitor_on_pipe,
    'monitor on a pipe with empty writes': monitor_after_empty_write,
    'monitor that reads a file': monitor_from_file,
    'monitor on the null device': output_without_input,
    'device on the null device removed': lambda: removed_device(subprocess.DEVNULL),
    'device on an open pipe removed': lambda: removed_device(subprocess.PIPE),
    **{name: lambda name=name: on_console(name) for name in CONSOLE_CASES},
}

parser = argparse.ArgumentParser(description='Checks how QEMU treats the end of standard input.')
parser.add_argument('exe', type=Path)
parser.add_argument('--plugins', type=Path)
parser.add_argument('--work', type=Path, default=Path(__file__).resolve().parent / 'work')
parser.add_argument('--seconds', type=float, default=3)
parser.add_argument('--case', action='append', help='only the cases whose name contains this')
parser.add_argument('--console', choices=CONSOLE_CASES, help=argparse.SUPPRESS)
options = parser.parse_args()
exe, work = options.exe.resolve(), options.work.resolve()
work.mkdir(parents=True, exist_ok=True)
env = dict(os.environ, TMP=str(work), TEMP=str(work),
           ANDROID_EMULATOR_LIBRARY_DIR=str((options.plugins or exe.parent.parent / 'lib/qemu').resolve()))

if options.console:
    try:
        print(CONSOLE_CASES[options.console](os.open('CONIN$', os.O_RDWR)))
    except (Failed, OSError, ValueError) as error:
        sys.exit(str(error))
    sys.exit()

failed = 0
chosen = {n: c for n, c in CASES.items() if not options.case or any(part in n for part in options.case)}
if not chosen:
    sys.exit('no such case')
for case_name, case in chosen.items():
    try:
        result = 'ok    ' + case_name + ': ' + case()
    except (Failed, OSError, ValueError) as error:
        failed += 1
        result = 'FAILED ' + case_name + ': ' + str(error)
    print(result, flush=True)
print('all passed' if not failed else f'{failed} failed')
sys.exit(1 if failed else 0)
