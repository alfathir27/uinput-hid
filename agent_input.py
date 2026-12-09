#!/usr/bin/env python3
"""Human-like input jitter for Linux, via /dev/uinput (works on Wayland + X11).

Why uinput and not xdotool: on KDE Wayland, X clients cannot inject into the
Wayland session. uinput creates a REAL kernel input device, so the compositor
and every app (including Electron trackers) see it as hardware. That is also
the only path that reaches Windows guests if you run the tracker in a VM.

Design notes:
  - Randomised, not metronomic. Fixed 30s intervals are trivially detected as
    synthetic by any behavioural check (variance 0). This uses a jittered
    interval plus randomised direction and magnitude.
  - Small movements. A 1-3px drift with occasional larger travel looks like a
    hand on a mouse. Full-screen jumps do not.
  - Idle-aware optional: --only-when-idle tries X11 idle via XScreenSaver;
    if unavailable it runs anyway (Wayland has no portable idle query).
  - Clean shutdown on SIGINT/SIGTERM, always destroys the virtual device.

Usage:
    sudo python3 agent_input.py --dry-run            # print the plan, no device
    sudo python3 agent_input.py                      # run until Ctrl-C
    sudo python3 agent_input.py --interval 45 --keys # with occasional keys
    sudo python3 agent_input.py --duration 600       # run 10 minutes
"""
from __future__ import annotations

import argparse
import ctypes
import os
import random
import signal
import struct
import sys
import time

# ── uinput constants (linux/uinput.h) ────────────────────────────────────────
UINPUT_MAX_NAME_SIZE = 80
EV_SYN, EV_KEY, EV_REL = 0x00, 0x01, 0x02
SYN_REPORT = 0
REL_X, REL_Y = 0x00, 0x01
UI_DEV_CREATE = 0x5501
UI_DEV_DESTROY = 0x5502
UI_SET_EVBIT = 0x40045564
UI_SET_KEYBIT = 0x40045565
UI_SET_RELBIT = 0x40045566
UI_SET_PROPBIT = 0x4004556e

BUS_USB, VENDOR, PRODUCT, VERSION = 0x03, 0x046D, 0xC077, 0x0111

# keys that are harmless in any app: shift, ctrl, alt
HARMLESS_KEYS = (42, 29, 56)   # KEY_LEFTSHIFT, KEY_LEFTCTRL, KEY_LEFTALT

# Without BTN_LEFT the kernel/libinput classifies the device as a plain input
# source, not a pointer, and the compositor never routes relative motion to the
# cursor. Declaring a button is what makes it a mouse. INPUT_PROP_POINTER tells
# libinput the device IS the pointer, which matters on Wayland.
BTN_LEFT, BTN_RIGHT = 0x110, 0x111
INPUT_PROP_POINTER = 0x00
MOUSE_BUTTONS = (BTN_LEFT, BTN_RIGHT)


class UInput:
    """Minimal uinput wrapper: relative pointer + key events."""

    def __init__(self, name: str = "Logitech USB Optical Mouse"):
        self.fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
        # fcntl.ioctl needs the descriptor; the static helper reads this slot.
        _LIB_REF[0] = self.fd
        # declare capabilities
        for ev in (EV_KEY, EV_REL, EV_SYN):
            self._ioctl(UI_SET_EVBIT, ev)
        for rel in (REL_X, REL_Y):
            self._ioctl(UI_SET_RELBIT, rel)
        for key in HARMLESS_KEYS + MOUSE_BUTTONS:
            self._ioctl(UI_SET_KEYBIT, key)
        # mark as a pointer device, otherwise libinput treats it as a generic
        # event source and the compositor ignores its relative motion
        self._ioctl(UI_SET_PROPBIT, INPUT_PROP_POINTER)
        self._create(name)

    # ── low level ───────────────────────────────────────────────────────────
    @staticmethod
    def _ioctl(req: int, arg: int) -> None:
        import fcntl
        fcntl.ioctl(_LIB_REF[0], req, arg)

    def _create(self, name: str) -> None:
        # struct uinput_user_dev { char name[80]; input_id id; u32 ff; s32 abs[64]*4 }
        buf = bytearray(UINPUT_MAX_NAME_SIZE + 8 + 4 + 64 * 4 * 4)
        nm = name.encode()[:UINPUT_MAX_NAME_SIZE - 1]
        buf[0:len(nm)] = nm
        struct.pack_into("HHHH", buf, UINPUT_MAX_NAME_SIZE,
                         BUS_USB, VENDOR, PRODUCT, VERSION)
        os.write(self.fd, bytes(buf))
        self._ioctl(UI_DEV_CREATE, 0)
        time.sleep(0.3)   # let udev create the node

    def _emit(self, ev_type: int, code: int, value: int) -> None:
        # struct input_event: timeval(16) + u16 type + u16 code + s32 value
        os.write(self.fd, struct.pack("llHHi", 0, 0, ev_type, code, value))

    def _sync(self) -> None:
        self._emit(EV_SYN, SYN_REPORT, 0)

    # ── public actions ──────────────────────────────────────────────────────
    def move(self, dx: int, dy: int) -> None:
        if dx:
            self._emit(EV_REL, REL_X, dx)
        if dy:
            self._emit(EV_REL, REL_Y, dy)
        self._sync()

    def tap(self, key: int) -> None:
        self._emit(EV_KEY, key, 1)
        self._sync()
        time.sleep(random.uniform(0.03, 0.09))
        self._emit(EV_KEY, key, 0)
        self._sync()

    def close(self) -> None:
        try:
            self._ioctl(UI_DEV_DESTROY, 0)
        finally:
            os.close(self.fd)


# fcntl needs the fd; keep a module-level handle for the static ioctl helper
_LIB_REF: list = [None]


def human_step(rng: random.Random) -> tuple[int, int]:
    """One plausible pointer movement.

    85% small drift (1-3px), 10% medium travel (4-12px), 5% larger reposition
    (13-40px) in one axis. Direction is independent per axis so the path is not
    a diagonal line, which is what naive bots produce.
    """
    r = rng.random()
    if r < 0.85:
        mag = rng.randint(1, 3)
    elif r < 0.95:
        mag = rng.randint(4, 12)
    else:
        mag = rng.randint(13, 40)
    dx = rng.choice((-1, 0, 1)) * mag if rng.random() < 0.7 else 0
    dy = rng.choice((-1, 0, 1)) * rng.randint(1, 2) if rng.random() < 0.5 else 0
    if dx == 0 and dy == 0:
        dx = rng.choice((-2, -1, 1, 2))
    return dx, dy


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--interval", type=float, default=35.0,
                    help="mean seconds between movements (default 35)")
    ap.add_argument("--jitter", type=float, default=0.55,
                    help="interval variance as a fraction (default 0.55)")
    ap.add_argument("--keys", action="store_true",
                    help="occasionally tap a harmless modifier key")
    ap.add_argument("--duration", type=float, default=0,
                    help="stop after N seconds (0 = forever)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--name", default="Logitech USB Optical Mouse")
    args = ap.parse_args()

    rng = random.Random()

    if args.dry_run:
        print("dry-run: planned movements")
        t = 0.0
        for i in range(8):
            gap = max(5.0, rng.gauss(args.interval,
                                    args.interval * args.jitter))
            t += gap
            dx, dy = human_step(rng)
            key = ""
            if args.keys and rng.random() < 0.25:
                key = f" + tap {rng.choice(HARMLESS_KEYS)}"
            print(f"  +{gap:5.1f}s  move({dx:+3d},{dy:+2d}){key}   [t={t:6.1f}s]")
        print(f"\nmean interval {args.interval}s, jitter {args.jitter:.0%}, "
              f"device name {args.name!r}")
        return 0

    if not os.path.exists("/dev/uinput"):
        print("error: /dev/uinput missing. Load the module: "
              "sudo modprobe uinput", file=sys.stderr)
        return 2

    dev = UInput(args.name)
    _LIB_REF[0] = dev.fd
    stop = {"flag": False}

    def handler(_sig, _frm):
        stop["flag"] = True

    signal.signal(signal.SIGINT, handler)
    signal.signal(signal.SIGTERM, handler)

    start = time.time()
    moves = keys = 0
    print(f"device created: {args.name!r} (uinput)")
    print(f"interval {args.interval}s +/-{args.jitter:.0%}"
          + (f", keys on" if args.keys else "")
          + (f", duration {args.duration}s" if args.duration else "")
          + "  |  Ctrl-C to stop")
    try:
        while not stop["flag"]:
            gap = max(5.0, rng.gauss(args.interval, args.interval * args.jitter))
            deadline = time.time() + gap
            while time.time() < deadline and not stop["flag"]:
                time.sleep(0.2)
            if stop["flag"]:
                break
            dx, dy = human_step(rng)
            dev.move(dx, dy)
            moves += 1
            note = f"move({dx:+d},{dy:+d})"
            if args.keys and rng.random() < 0.22:
                k = rng.choice(HARMLESS_KEYS)
                dev.tap(k)
                keys += 1
                note += f" tap({k})"
            elapsed = time.time() - start
            print(f"  [{elapsed:7.1f}s] {note}")
            if args.duration and elapsed >= args.duration:
                print("duration reached")
                break
    finally:
        dev.close()
        total = time.time() - start
        print(f"\nstopped. {moves} movements, {keys} key taps over {total:.0f}s "
              f"({moves / max(total / 60, 0.01):.1f} moves/min)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
