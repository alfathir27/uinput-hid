#!/usr/bin/env python3
"""Run agent_input headless via systemd --user, so it survives the SSH session
closing and starts with the session.

Why systemd --user and not nohup:
  - nohup dies on logout if the session is torn down; a user unit is supervised
    and restarts on failure
  - the unit runs inside the graphical session, so it can reach the compositor
  - journalctl gives you the log without keeping a terminal open

Install:
    python3 install_service.py            # writes + enables + starts
    python3 install_service.py --remove   # uninstall
    python3 install_service.py --status
"""
import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

UNIT_NAME = "agent-input-jitter.service"
UNIT_DIR = Path(os.path.expanduser("~/.config/systemd/user"))
SRC = Path("/tmp/agent_input.py")
DST_DIR = Path(os.path.expanduser("~/bin"))

UNIT = """[Unit]
Description=Human-like input jitter (uinput virtual mouse)
After=graphical-session.target
PartOf=graphical-session.target

[Service]
Type=simple
ExecStart=/usr/bin/python3 -u %h/bin/agent_input.py --interval 45 --jitter 0.6 --keys
Restart=on-failure
RestartSec=20
# keep it light: this must never be the reason the desktop stutters
Nice=10
IOSchedulingClass=idle
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=graphical-session.target
"""


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=60, **kw)


def status():
    r = run(["systemctl", "--user", "status", UNIT_NAME, "--no-pager"])
    print(r.stdout or r.stderr)
    j = run(["journalctl", "--user", "-u", UNIT_NAME, "-n", "15", "--no-pager"])
    print(j.stdout or j.stderr)


def install():
    if not SRC.exists():
        print(f"error: {SRC} missing; copy agent_input.py there first", file=sys.stderr)
        return 2
    DST_DIR.mkdir(parents=True, exist_ok=True)
    dst = DST_DIR / "agent_input.py"
    shutil.copy2(SRC, dst)
    dst.chmod(0o755)
    print(f"installed binary: {dst}")

    UNIT_DIR.mkdir(parents=True, exist_ok=True)
    unit_path = UNIT_DIR / UNIT_NAME
    unit_path.write_text(UNIT)
    print(f"wrote unit: {unit_path}")

    for cmd in (["systemctl", "--user", "daemon-reload"],
                ["systemctl", "--user", "enable", "--now", UNIT_NAME]):
        r = run(cmd)
        print(f"  {' '.join(cmd[2:])}: exit {r.returncode}"
              + (f" {r.stderr.strip()[:120]}" if r.returncode else ""))

    r = run(["systemctl", "--user", "is-active", UNIT_NAME])
    print(f"\nactive: {r.stdout.strip() or r.stderr.strip()}")
    r = run(["systemctl", "--user", "show", "-p", "MainPID", "--value", UNIT_NAME])
    print(f"MainPID: {r.stdout.strip()}")
    print("\nlog:")
    j = run(["journalctl", "--user", "-u", UNIT_NAME, "-n", "8", "--no-pager"])
    print(j.stdout or j.stderr)
    return 0


def remove():
    for cmd in (["systemctl", "--user", "disable", "--now", UNIT_NAME],):
        r = run(cmd)
        print(f"  {r.returncode}", r.stderr.strip()[:120])
    p = UNIT_DIR / UNIT_NAME
    if p.exists():
        p.unlink()
        print(f"removed {p}")
    run(["systemctl", "--user", "daemon-reload"])
    print("done")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--remove", action="store_true")
    ap.add_argument("--status", action="store_true")
    a = ap.parse_args()
    if a.status:
        status()
    elif a.remove:
        sys.exit(remove())
    else:
        sys.exit(install())
