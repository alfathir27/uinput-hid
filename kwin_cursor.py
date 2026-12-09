#!/usr/bin/env python3
"""Measure the real cursor position from KWin itself, not from Xwayland.

X11 clients on a Wayland session see a stale pointer, so xdotool reports a
constant position no matter what happens. This loads a tiny KWin script that
writes workspace.cursorPos to a file, which is ground truth from the compositor.

Usage: python3 kwin_cursor.py [outfile]
"""
import json
import os
import subprocess
import sys
import time

BUS = "unix:path=/run/user/1000/bus"
OUT = sys.argv[1] if len(sys.argv) > 1 else "/tmp/kwin_cursor.json"


def sh(cmd, timeout=20):
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
    return (r.stdout or "") + (r.stderr or "")


def write_script(path, out):
    # KWin scripting is QML/JS. readConfig/writeConfig is not available, so we
    # use a timer that appends to a file through the print() hook captured by
    # qDebug -> journal. Simpler: write via callDBus is overkill. Instead export
    # the value once per second using print(), then read journalctl --user -u kwin.
    script = f"""
const t = new QTimer();
t.interval = 800;
t.timeout.connect(function() {{
    const p = workspace.cursorPos;
    print("CURSORPOS " + Math.round(p.x) + " " + Math.round(p.y) + "\\n");
}});
t.start();
"""
    with open(path, "w") as f:
        f.write(script)


def main():
    script_path = "/tmp/kwin_cursor_probe.js"
    write_script(script_path, OUT)

    # unload any previous instance
    sh(f'DBUS_SESSION_BUS_ADDRESS={BUS} qdbus6 org.kde.KWin /Scripting '
       f'org.kde.kwin.Scripting.unloadScript kwin_cursor_probe')

    r = sh(f'DBUS_SESSION_BUS_ADDRESS={BUS} qdbus6 org.kde.KWin /Scripting '
           f'org.kde.kwin.Scripting.loadScript {script_path} kwin_cursor_probe')
    print("loadScript ->", r.strip())

    r = sh(f'DBUS_SESSION_BUS_ADDRESS={BUS} qdbus6 org.kde.KWin /Scripting '
           f'org.kde.kwin.Scripting.start')
    print("start ->", r.strip())

    time.sleep(2.0)

    print("\n--- kwin journal (CURSORPOS lines) ---")
    j = sh("journalctl --user -n 400 --no-pager -o cat 2>/dev/null | grep CURSORPOS | tail -6")
    print(j.strip() or "  (no output; KWin may not be the journal writer)")
    if not j.strip():
        j2 = sh("journalctl _COMM=kwin_wayland -n 400 --no-pager -o cat 2>/dev/null "
                "| grep CURSORPOS | tail -6")
        print(j2.strip() or "  (also empty from kwin_wayland)")

    sh(f'DBUS_SESSION_BUS_ADDRESS={BUS} qdbus6 org.kde.KWin /Scripting '
       f'org.kde.kwin.Scripting.unloadScript kwin_cursor_probe')
    print("\nprobe unloaded")
    return 0


if __name__ == "__main__":
    sys.exit(main())
