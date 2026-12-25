"""Compare Android and host screenshots on a dedicated, running Windows Next test instance.

Build probe/DimProbe.java with probe/build.ps1, then install dim.apk on the test instance.
Requires Python 3.10 and Pillow. Use --baseline for the affected unmodified engine.
"""

import argparse
import json
import subprocess
import time
from io import BytesIO
from pathlib import Path

from PIL import Image

PACKAGE = "org.modavd.dimtest"


def run(*args):
    return subprocess.check_output(args, timeout=30)


def rgb(image, xy):
    return image.convert("RGB").getpixel(xy)


def delta(a, b):
    return max(abs(x - y) for x, y in zip(a, b))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--index", required=True, type=int)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--baseline", action="store_true")
    args = parser.parse_args()
    root = args.root.resolve()
    config = json.loads((root / "mas-avd.json").read_text(encoding="utf-8-sig"))
    port = int(config.get("scriptAdbServerPort") or 20049)
    if port == 5037 or config.get("shareDefaultAdbServer"):
        raise RuntimeError("Use an isolated test instance with a private ADB server")
    data = json.loads(run(root / "tools/modavd.exe", "--root", root, "--json",
                          "info", str(args.index)))["data"]
    if data["engine"] != "next" or not data["booted"]:
        raise RuntimeError("Start the Next test instance first")
    adb = [root / "sdk/platform-tools/adb.exe", "-P", str(port)]
    address = data["adb_address"]
    if address != f"127.0.0.1:{data['ports']['adb']}":
        raise RuntimeError("Unexpected ADB address")
    run(*adb, "connect", address)
    guest = [*adb, "-s", address]
    console = [*adb, "-s", data["serial"], "emu"]
    if run(*console, "avd", "name").splitlines()[0].decode() != data["name"]:
        raise RuntimeError("Test instance does not match the console")
    args.out.mkdir(parents=True, exist_ok=False)
    for dim in [-1, -3, 0, 25, 50, 65, 80, 100, -2]:
        result = run(*guest, "shell", "am", "start", "-W", "-n", PACKAGE + "/.DimProbe",
                     "--ei", "dim", str(dim))
        if b"Status: ok" not in result:
            raise RuntimeError("Install the dim probe on this test instance first")
        time.sleep(2)
        prefix = args.out.resolve() / f"dim{dim}"
        raw = run(*guest, "exec-out", "screencap", "-p")
        prefix.with_suffix(".android.png").write_bytes(raw)
        host = prefix.with_suffix(".host.png")
        run(*console, "screenrecord", "screenshot", host)
        with Image.open(BytesIO(raw)) as a, Image.open(host) as b:
            if a.size != b.size or a.width <= a.height:
                raise AssertionError("Use matching landscape screenshots")
            xy = a.width // 12, a.height // 2
            background, actual = rgb(a, xy), rgb(b, xy)
            center = a.width // 2 - 125, a.height // 2
            foreground = rgb(a, center)
            if dim == -2:
                if not (10 < min(background) <= max(background) < 240):
                    raise AssertionError("Expected a system notification permission dialog")
            else:
                expected = 255 * (1 - max(dim, 0) / 100)
                if delta(background, (expected,) * 3) > 1:
                    raise AssertionError((dim, "unexpected Android background", background))
                fill = {-1: (255,) * 3, -3: (127,) * 3}.get(dim, (84, 92, 140))
                if delta(foreground, fill) > 1:
                    raise AssertionError((dim, "unexpected Android foreground", foreground))
            expected = background
            if args.baseline and (dim > 0 or dim == -2):
                expected = tuple(v / 2 for v in background)
            print(dim, "Android", background, "host", actual, "foreground", foreground)
            if delta(expected, actual) > 1 or delta(foreground, rgb(b, center)) > 1:
                raise AssertionError(f"Compositor mismatch for dim={dim}")


if __name__ == "__main__":
    main()
