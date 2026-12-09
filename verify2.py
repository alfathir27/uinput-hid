#!/usr/bin/env python3
"""Verify delivery properly: read the event node in a background thread WHILE
emitting, so events cannot be missed. Sequential read after emit always shows 0
because the kernel already handed them to the compositor.
"""
import os
import re
import struct
import subprocess
import sys
import threading
import time

sys.path.insert(0, "/tmp")
import agent_input as AI  # noqa: E402

NAME = "Logitech USB Optical Mouse"
captured = []
stop = threading.Event()


def reader(node):
    try:
        fd = os.open(node, os.O_RDONLY | os.O_NONBLOCK)
    except Exception as e:
        print(f"   reader: cannot open {node}: {e}")
        return
    try:
        while not stop.is_set():
            try:
                data = os.read(fd, 24)
            except BlockingIOError:
                time.sleep(0.005)
                continue
            except OSError:
                break
            if not data:
                break
            if len(data) >= 24:
                _, _, typ, code, val = struct.unpack("llHHi", data[:24])
                if typ != 0:      # skip pure SYN noise for readability
                    captured.append((typ, code, val))
    finally:
        os.close(fd)


def main():
    before = len([b for b in subprocess.run(
        ["cat", "/proc/bus/input/devices"], capture_output=True, text=True
    ).stdout.split("\n\n") if NAME in b])
    print(f"before: {before} device(s) named {NAME!r}")

    dev = AI.UInput(NAME)
    time.sleep(0.6)

    out = subprocess.run(["cat", "/proc/bus/input/devices"],
                         capture_output=True, text=True).stdout
    block = [b for b in out.split("\n\n") if NAME in b][-1]
    m = re.search(r"Handlers=(.*)", block)
    ev = [h for h in (m.group(1).split() if m else []) if h.startswith("event")]
    node = "/dev/input/" + ev[-1]
    print(f"device registered, node {node}")

    th = threading.Thread(target=reader, args=(node,), daemon=True)
    th.start()
    time.sleep(0.15)

    print("emitting 6 moves + 2 taps over ~1.2s ...")
    for dx, dy in ((3, -1), (1, 1), (-2, 0), (2, 2), (-1, -1), (4, 0)):
        dev.move(dx, dy)
        time.sleep(0.12)
    dev.tap(42)
    time.sleep(0.1)
    dev.tap(29)
    time.sleep(0.4)

    stop.set()
    th.join(timeout=2.0)

    print(f"\nevents captured: {len(captured)}")
    kinds = {0: "SYN", 1: "KEY", 2: "REL"}
    rel = [c for c in captured if c[0] == 2]
    key = [c for c in captured if c[0] == 1]
    print(f"  REL (pointer) events: {len(rel)}")
    for t, c, v in rel[:10]:
        axis = "X" if c == 0 else "Y"
        print(f"    REL_{axis} = {v:+d}")
    print(f"  KEY events: {len(key)}")
    for t, c, v in key[:8]:
        print(f"    KEY code={c} value={v}  ({'press' if v else 'release'})")

    dev.close()
    time.sleep(0.7)
    after = len([b for b in subprocess.run(
        ["cat", "/proc/bus/input/devices"], capture_output=True, text=True
    ).stdout.split("\n\n") if NAME in b])
    print(f"\nafter destroy: {after} device(s)")

    ok = len(rel) >= 6 and len(key) >= 4 and after <= before
    print("RESULT:", "SOLID" if ok else "INCOMPLETE",
          f"- {len(rel)} REL + {len(key)} KEY delivered, device cleanly removed")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
