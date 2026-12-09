#!/usr/bin/env python3
"""Keep the virtual device alive and dump how udev/libinput classify it.

The failure mode we are chasing: the device registers in
/proc/bus/input/devices but the compositor never routes it as a pointer. The
cause is visible in the udev properties (ID_INPUT_MOUSE vs ID_INPUT_KEYBOARD)
and in the libinput device list.
"""
import os
import subprocess
import sys
import time

sys.path.insert(0, "/tmp")
import agent_input as AI  # noqa: E402


def sh(cmd):
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=20)
    return (r.stdout or "") + (r.stderr or "")


def main():
    dev = AI.UInput("Logitech USB Optical Mouse")
    time.sleep(1.0)

    ev = None
    out = sh("cat /proc/bus/input/devices")
    for block in out.split("\n\n"):
        if "Logitech USB Optical Mouse" in block:
            for line in block.splitlines():
                if line.strip().startswith("H:"):
                    for h in line.split("=", 1)[1].split():
                        if h.startswith("event"):
                            ev = h
    print("event node:", ev)

    print("\n=== /proc block ===")
    for block in out.split("\n\n"):
        if "Logitech USB Optical Mouse" in block:
            print(block.strip())

    if ev:
        print(f"\n=== udev properties for {ev} ===")
        props = sh(f"udevadm info --query=property --name=/dev/input/{ev}")
        for line in props.splitlines():
            if any(k in line for k in ("ID_INPUT", "ID_PATH", "ID_MODEL", "DEVPATH")):
                print("  ", line)
        print("\n=== udev info (query=all, first 20) ===")
        print("\n".join(sh(f"udevadm info --name=/dev/input/{ev}").splitlines()[:20]))

    print("\n=== libinput list-devices (grep) ===")
    li = sh("libinput list-devices 2>/dev/null | grep -A4 -i 'logitech usb optical'")
    print(li or "  (libinput not available or no match)")

    print("\n=== seat / session ===")
    print("  loginctl:", sh("loginctl list-sessions --no-legend | head -4").strip())
    print("  can we see the seat device list:", sh("ls /dev/input/by-path 2>/dev/null | head -5").strip())

    dev.close()
    print("\ndevice closed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
