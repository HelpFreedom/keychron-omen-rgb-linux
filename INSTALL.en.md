# Installation

*[Русская версия](INSTALL.md)*

## Before you start

Make sure the hardware matches. This project works **only** with:

- **Keychron K3 Version 2** (marked `K3E3` underneath), RGB, stock firmware.
  Check: with the cable connected, `lsusb` should show `ID 05ac:024f`.
- **HP OMEN 17-ck0xxx** with the four-zone RGB keyboard.

Python 3 is required. There are no external dependencies.

The two halves are independent — if you only have one of the devices, just
skip the other part.

---

## Part 1. Keychron K3

### 1.1 Connect the cable

Set the switch on the side of the keyboard to **Cable**.

This is a hard requirement, not a convenience. Over Bluetooth the keyboard
exposes no backlight control channel at all: over USB it declares a 64-byte
HID feature report, over Bluetooth none. Attempting to reach it through the
control channel is not merely rejected — it tears down the HID session, after
which the keyboard has to be woken up by hand.

### 1.2 Install the access rule

```sh
sudo sh install-keychron.sh
```

The script installs a udev rule into `/etc/udev/rules.d/`, reloads the rules
and checks that you are in the `plugdev` group. If you are not, it prints the
command to fix that; you will need to log out and back in afterwards.

### 1.3 Test

```sh
python3 kbdlight.py status
python3 kbdlight.py static --color '#ff0000' --brightness 15
```

The keyboard should turn red. If it reports no permissions, replug the cable
so the udev rule fires when the device appears.

### 1.4 Hook it into your wallpaper switch

In your wallpaper script, **after** `wal` has run, add:

```sh
sh /path/to/project/wall-hook.sh
```

For example, if a daemon script rotates your wallpapers in a loop:

```sh
wal -i "$file"
# ... your terminal, Telegram, browser themes ...
sh /path/to/project/wall-hook.sh
```

The hook checks whether the keyboard is attached and exits quietly if it is
not, so it will never break your pipeline.

---

## Part 2. HP OMEN laptop

### 2.1 First confirm your model is suitable

```sh
sudo python3 omen-probe.py
```

Look at the `_WDG` section: it must contain the GUID
`5FB7F034-2C63-45E9-BE91-3D44E2C707E4` served by method `WMAA`. If it is
absent, there is no point going further.

### 2.2 Install the acpi_call module

It is a small general-purpose kernel module. It replaces **nothing** and can
be unloaded with a single command.

```sh
# Debian / Ubuntu
sudo apt-get install acpi-call-dkms

# Arch
sudo pacman -S acpi_call-dkms

# Fedora
sudo dnf install acpi_call-kmod
```

### 2.3 Ask the firmware about the zones

```sh
sudo modprobe acpi_call
sudo python3 omenlight.py caps
```

The expected answer says four zones are present. If it says they are not,
your model does not have this backlight and the service is pointless.

### 2.4 Install the service

```sh
sudo sh install-omen.sh
```

The installer arranges for the module to load at boot, generates a systemd
unit with your paths and starts it. **This is the last time `sudo` is
needed** — from then on the service does the work itself.

Settings can be given up front:

```sh
sudo FPS=15 MIN_TIME=1 MAX_TIME=4 BRIGHTNESS=80 MODE=random sh install-omen.sh
```

| Variable | Default | Meaning |
|---|---|---|
| `MODE` | `random` | `random` — zones drift independently; `wave` — a travelling wave |
| `FPS` | `10` | frames per second |
| `MIN_TIME`, `MAX_TIME` | `3`, `8` | transition duration bounds, seconds |
| `BRIGHTNESS` | `100` | brightness, 0–100 |
| `COLORS_JSON` | `~/.cache/wal/colors.json` | where to read the palette from |

### 2.5 Switch the backlight on

If it stays dark after installation, press the backlight key on the keyboard
itself, usually **Fn+F4**. That is a separate hardware switch and cannot be
controlled from software.

---

## Verify

```sh
sh check-setup.sh
```

Checks every link in the chain and reports whether the setup will survive a
reboot. It changes nothing, so run it as often as you like.

---

## Troubleshooting

**The Keychron is not found.** Check the switch (`Cable`) and
`lsusb | grep 05ac`. Bluetooth control is impossible — that is not a setting.

**"Root required" on the laptop side.** By design: `/proc/acpi/call` is
root-only. For everyday use rely on the service, which does everything itself.

**The service will not start.** `systemctl status omen-keyboard-light` and
`journalctl -u omen-keyboard-light -n 50`. A common cause is `acpi_call`
failing to rebuild after a kernel upgrade: check `sudo dkms status`.

**The laptop backlight does not react.** Check `Fn+F4` and the brightness:
`sudo python3 omenlight.py read` — if it shows brightness 0, run
`sudo python3 omenlight.py brightness 100`.

**Colours look washed out.** Raise the saturation floor: `KBD_SATURATION=1.0`
for the Keychron. The reason is explained in the README.

**The Keychron's lighting configuration got confused.** The keyboard has a
factory reset: **Fn+Z+J**.

---

## Uninstall

```sh
# laptop
sudo systemctl disable --now omen-keyboard-light.service
sudo rm /etc/systemd/system/omen-keyboard-light.service
sudo rm /etc/modules-load.d/acpi_call.conf
sudo systemctl daemon-reload

# Keychron
sudo rm /etc/udev/rules.d/60-keychron-hidraw.rules
sudo udevadm control --reload-rules
```

Then remove the `wall-hook.sh` line from your wallpaper script.
