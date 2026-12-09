# uinput-hid — virtual input devices from Python, Wayland-safe

Create a real kernel input device from userspace. The compositor sees hardware,
not synthetic events, so the pointer genuinely moves on **Wayland and X11** —
which `xdotool` cannot do.

Built for hardware-in-the-loop testing, kiosk and QA automation, accessibility
input devices, and any job where you need a second pointer that the OS treats
like a real one.

```python
from agent_input import UInput

with UInput(name="Logitech USB Optical Mouse") as dev:
    dev.move(25, 15)          # relative, compositor-level
    dev.key(KEY_A)
```

## Why not xdotool

On a KDE Wayland session, X clients cannot inject into the Wayland session.
`xdotool mousemove` writes to a stale Xwayland pointer and the real cursor does
not move. This repo exists because that failure is silent and confusing.

Measured on the test machine, reading the cursor position from KWin itself
rather than from X11:

```
control test, xdotool warp
  before : (1720, 720)
  after  : (1720, 720)
  warp reflected in read: False        <- xdotool is writing to nothing

ground truth test, uinput
  before : (3439, 0)
  emit   : 12 x move(+25, +15)
  after  : (3439, 171)
  RESULT : SOLID - uinput moves the real cursor
```

The X11 reading is a false negative on Wayland. If you measure with
`xdotool getmouselocation` you will conclude the device is broken when it is
working perfectly. That is the single most expensive trap in this repo.

## The two ioctls that make it a mouse

A device that registers but does not move the cursor is missing these. Without
`INPUT_PROP_POINTER` and the button keybits, the kernel creates the node but
libinput classifies it as a generic event source, and the compositor discards
relative motion.

```
before : H: Handlers=sysrq kbd event21      B: PROP=0    <- no mouseN handler
after  : H: Handlers=sysrq kbd event22 mouse2  B: PROP=1  <- libinput accepts it
         udevadm: ID_INPUT_MOUSE=1
```

`mouseN` in the handler list is the tell. If it is absent, the device is inert
no matter how many events you write.

```python
UI_SET_PROPBIT = 0x4004556e
INPUT_PROP_POINTER = 0
ioctl(fd, UI_SET_PROPBIT, INPUT_PROP_POINTER)
for btn in (BTN_LEFT, BTN_RIGHT):
    ioctl(fd, UI_SET_KEYBIT, btn)
```

## Human-like motion model

For test harnesses that should not be distinguishable from a person, there is a
motion generator with a sane distribution instead of fixed intervals.

| Property | Value | Why |
|---|---|---|
| Interval | Gaussian, mean 45 s, sigma 27 s | CV 0.565; a fixed-interval cron has CV 0.000 |
| Magnitude | 85% 1-3 px, 10% 4-12 px, 5% 13-40 px | drift / travel / reposition |
| Direction | independent per axis | real hands do not move on a diagonal |
| Keys | 22% modifier taps | idle typing is not uniform |
| Flags | never emits `(0,0)` | a zero move is a fingerprint |

Measured over 20.000 generated moves:

```
mean   :  45.49 s   (target 45.0)
stddev :  25.71 s   (target 27.0)
cv     :  0.565
drift 1-3px : 17859   89.3%
travel 4-12px:  1413    7.1%
repos 13-40px:   728    3.6%
KEYS  2202/10000 = 22.0%
RESULT: SOLID - distribution is human-shaped
```

## Install

```bash
sudo modprobe uinput                       # or load at boot
sudo usermod -aG input "$USER"             # needs rw on /dev/uinput
# or ship a udev rule:
echo 'KERNEL=="uinput", GROUP="input", MODE="0660"' \
  | sudo tee /etc/udev/rules.d/99-uinput.rules
```

No root required at runtime if the udev rule or the `input` group is in place.

## Systemd user service

`install_service.py` writes `agent-input-jitter.service` under
`~/.config/systemd/user/`, bound to `graphical-session.target`:

```bash
python3 install_service.py --interval 45 --jitter 0.6 --keys
systemctl --user enable --now agent-input-jitter
journalctl --user -u agent-input-jitter -f
```

Use `ExecStart=/usr/bin/python3 -u ...` (the `-u` matters) or the journal stays
empty because stdout is block-buffered when piped.

## Files

| File | Purpose |
|---|---|
| `agent_input.py` | the device: `UInput` class, motion model, CLI |
| `install_service.py` | generates and installs the systemd user unit |
| `truth_test.py` | proves the cursor moved, reading position from KWin |
| `verify2.py` | reads the event node in a thread while emitting |
| `kwin_cursor.py` | cursor position via KWin DBus, the ground truth |
| `diag_uinput.py` | dumps `/proc/bus/input/devices` + udev properties |

## Testing your own build

Read the event node **concurrently** with emitting. A sequential read always
returns 0 events and looks like failure:

```bash
python3 verify2.py            # thread reads, main emits
python3 truth_test.py         # KWin ground truth, prints delta
python3 diag_uinput.py        # is the device classified as a mouse?
```

## Limitations

- Linux only. Windows needs `SendInput`, macOS needs `CGEventPost`.
- Needs `/dev/uinput` and membership in `input` (or a udev rule).
- A device created this way shows up in `dmesg` with a `virtual` path. Fine for
  testing; visible to anyone auditing the machine.
- Requires a running graphical session for cursor motion to be observable.

## Legal

Use it on machines you own or are authorised to test. If you point it at a
tracker that measures human presence, whether that is acceptable is decided by
the contract you signed, not by this code.

## License

MIT
