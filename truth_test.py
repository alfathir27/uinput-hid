#!/usr/bin/env python3
"""Ground-truth test: read cursor from KWin, emit uinput moves, read again.

KWin reports workspace.cursorPos, which is the compositor's own truth. X11
clients (xdotool) see a stale pointer on this session, which is why the earlier
tests wrongly concluded "no movement".
"""
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, "/tmp")
import agent_input as AI  # noqa: E402

BUS = "unix:path=/run/user/1000/bus"
SCRIPT = "/tmp/kwin_cursor_probe2.js"


def sh(cmd, timeout=25):
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
    return (r.stdout or "") + (r.stderr or "")


def qdbus(method):
    return sh(f"DBUS_SESSION_BUS_ADDRESS={BUS} qdbus6 org.kde.KWin /Scripting "
              f"org.kde.kwin.Scripting.{method}")


def start_probe():
    with open(SCRIPT, "w") as f:
        f.write("""
const t = new QTimer();
t.interval = 500;
t.timeout.connect(function() {
    const p = workspace.cursorPos;
    print("CURSORPOS " + Math.round(p.x) + " " + Math.round(p.y) + "\\n");
});
t.start();
""")
    qdbus("unloadScript kwin_cursor_probe2")
    r = qdbus(f"loadScript {SCRIPT} kwin_cursor_probe2")
    qdbus("start")
    time.sleep(1.2)
    return r.strip()


def latest_pos():
    """Newest CURSORPOS from the journal."""
    out = sh("journalctl _COMM=kwin_wayland -n 300 --no-pager -o cat 2>/dev/null "
             "| grep CURSORPOS | tail -1")
    if not out.strip():
        out = sh("journalctl --user -n 300 --no-pager -o cat 2>/dev/null "
                 "| grep CURSORPOS | tail -1")
    m = re.search(r"CURSORPOS (\d+) (\d+)", out)
    return (int(m.group(1)), int(m.group(2))) if m else None


def main():
    print("loadScript ->", start_probe())
    p0 = latest_pos()
    print("cursor (KWin) before:", p0)
    if p0 is None:
        print("FAIL: cannot read cursor from KWin")
        return 2

    dev = AI.UInput("Logitech USB Optical Mouse")
    time.sleep(0.6)
    print("emitting 12 moves of (+25, +15) ...")
    for _ in range(12):
        dev.move(25, 15)
        time.sleep(0.1)
    time.sleep(1.0)

    p1 = latest_pos()
    print("cursor (KWin) after :", p1)
    dev.close()

    if p1:
        dx, dy = p1[0] - p0[0], p1[1] - p0[1]
        print(f"\ndelta: dx={dx:+d} dy={dy:+d}  (expected ~+300, +180)")
        ok = abs(dx) > 5 or abs(dy) > 5
        print("RESULT:", "SOLID - uinput moves the real cursor" if ok
              else "FAIL - compositor ignored the device")
    else:
        ok = False
        print("FAIL: no post reading")

    qdbus("unloadScript kwin_cursor_probe2")
    print("probe unloaded")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
