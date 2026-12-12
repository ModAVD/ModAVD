"""Sample the fullscreen Probe activity through ModAVDExtras on Windows.

Run with numpy installed. Start Probe first, hide system overlays and let the
launch animation finish. Use --black only with Probe's "black" extra enabled.
Start sampling before tick 40000 and include at least one complete black interval.
The output is CSV. The script never starts or stops an emulator.
"""
import argparse
import ctypes as ct
import sys
import time

import numpy as np


class Params(ct.Structure):
    _fields_ = [
        ("size", ct.c_uint32), ("address", ct.c_char_p), ("port", ct.c_int),
        ("name", ct.c_char_p), ("flags", ct.c_uint32), ("timeout_ms", ct.c_int),
    ]


class Frame(ct.Structure):
    _fields_ = [
        ("size", ct.c_uint32), ("width", ct.c_int32), ("height", ct.c_int32),
        ("stride", ct.c_int32), ("format", ct.c_uint32), ("number", ct.c_uint32),
        ("timestamp_us", ct.c_uint64),
    ]


def check_transitions(ticks):
    """A black run with two visible neighbors must cross a 180-tick boundary."""
    previous = None
    pending = False
    intervals = 0
    for tick in ticks:
        if tick == -1:
            pending = True
            continue
        if previous is not None:
            # Two base-200 digits wrap independently of the black intervals.
            tick = previous + (tick - previous) % 40000
            if pending:
                if previous // 180 == tick // 180:
                    return False
                intervals += 1
        if tick % 180 >= 150:
            return False
        previous = tick
        pending = False
    return intervals > 0


def sample(lib, handle, args):
    frame = Frame(ct.sizeof(Frame))
    rgba, bottom_up = 3, 1
    rc = lib.modavd_capture(handle, 0, rgba, bottom_up, None, 0, ct.byref(frame))
    if rc or not frame.width or not frame.height:
        raise RuntimeError(f"query failed ({rc})")
    pixels = np.empty(frame.width * frame.height, np.uint32)
    data = pixels.ctypes.data_as(ct.c_void_p)
    print("start_us,end_us,rc,number,timestamp_us,tick,mixed")
    bad = black = good = 0
    seen = set()
    ticks = []
    previous = last_tick = None
    due = time.perf_counter()
    end = due + args.seconds
    while time.perf_counter() < end:
        start = time.time_ns() // 1000
        rc = lib.modavd_capture(handle, 0, rgba, bottom_up, data, ct.c_size_t(pixels.nbytes),
                               ct.byref(frame))
        finish = time.time_ns() // 1000
        if rc:
            print(f"{start},{finish},{rc},,,,")
            bad += 1
        else:
            if frame.width * frame.height != pixels.size:
                raise RuntimeError("display size changed")
            color = int(pixels[pixels.size // 2])
            mixed = not np.all(pixels == color)
            r, g, b = color & 255, (color >> 8) & 255, (color >> 16) & 255
            tick = r - 32 + (g - 32) * 200
            if r == g == b == 0:
                tick = -1
                black += 1
                valid = args.black
            else:
                valid = 32 <= r < 232 and 32 <= g < 232 and b == 32 + tick * 73 % 200
                # The probe wraps its two base-200 digits every 40000 ticks.
                if last_tick is not None:
                    valid &= (tick - last_tick) % 40000 < 20000
                last_tick = tick
                seen.add(tick)
            if args.black:
                ticks.append(tick)
            if previous is not None:
                n, ts, last_color = previous
                if n == frame.number:
                    valid &= (frame.timestamp_us, color) == (ts, last_color)
                else:
                    valid &= ((frame.number - n) & 0x7fffffff) < 0x40000000
                    valid &= frame.timestamp_us >= ts
            previous = frame.number, frame.timestamp_us, color
            bad += int(mixed or not valid or not frame.timestamp_us)
            good += 1
            print(f"{start},{finish},0,{frame.number},{frame.timestamp_us},{tick},{int(mixed)}")
        due = max(due + 1 / args.rate, time.perf_counter())
        time.sleep(max(0, due - time.perf_counter()))
    print(f"captures={good} bad={bad} black={black} distinct={len(seen)}", file=sys.stderr)
    if args.black and not check_transitions(ticks):
        print("Unexpected or incomplete black intervals", file=sys.stderr)
        return 1
    return int(bad > 0 or len(seen) < 2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dll")
    parser.add_argument("port", type=int, help="test instance console port")
    parser.add_argument("--seconds", type=int, default=120)
    parser.add_argument("--rate", type=int, default=30)
    parser.add_argument("--black", action="store_true")
    args = parser.parse_args()
    if args.seconds < 1 or args.rate < 1:
        parser.error("seconds and rate must be positive")
    lib = ct.CDLL(args.dll)
    params = Params(ct.sizeof(Params), None, args.port, b"frame-probe", 1, 0)
    handle = ct.c_void_p()
    rc = lib.modavd_open(ct.byref(params), ct.byref(handle))
    if rc:
        raise RuntimeError(f"open failed ({rc})")
    try:
        return sample(lib, handle, args)
    finally:
        lib.modavd_close(handle)


if __name__ == "__main__":
    sys.exit(main())
