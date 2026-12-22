# Keyboard backlight driven by your wallpaper

*[Русская версия](README.md) — the Russian README is the primary one.*

<p>
  <a href="https://www.youtube.com/@Black_Triangle"><img src=".github/channels/youtube.svg" alt="YouTube · Black Triangle" width="132" height="36"></a>
  <a href="https://t.me/black_triangle_tg"><img src=".github/channels/telegram.svg" alt="Telegram · Black Triangle" width="132" height="36"></a>
  <a href="https://max.ru/black_triangle_tg"><img src=".github/channels/max.svg" alt="MAX · Black Triangle" width="132" height="36"></a>
  <a href="https://vkvideo.ru/@club236684424"><img src=".github/channels/vk-video-en.svg" alt="VK Video · Black Triangle" width="132" height="36"></a>
</p>

Change the wallpaper, and the keyboard backlight follows. Colours come from
the [pywal](https://github.com/dylanaraps/pywal) palette — the same one that
themes your terminal, Telegram and browser.

![Both keyboards in the wallpaper's colours](docs/photo.jpg)

![New wallpaper, new colours](docs/photo2.jpg)

---

## ⚠️ This is not a general-purpose tool

It was written for **two specific devices** and will not work on anything
else:

| Device | Exact model |
|---|---|
| External keyboard | **Keychron K3 Version 2** (marked `K3E3`), optical, RGB, stock firmware — **not** QMK, **not** Pro, **not** Max. Enumerates as HID `05AC:024F` |
| Laptop | **HP OMEN 17-ck0xxx** with the four-zone RGB keyboard |

This is not a "not supported yet" situation. Both protocols are proprietary
and were reverse engineered against these specific firmwares. A different
Keychron almost certainly speaks a different protocol; a different OMEN may
have no zones at all.

You can check your laptop without installing anything:

```sh
sudo python3 omen-probe.py
```

Tested on Debian 11, kernel 5.10. Needs Python 3 and no external packages.

---

## What you actually get

| Device | Result |
|---|---|
| **Keychron K3** | every palette colour scattered across the 84 keys, static |
| **HP OMEN** | four zones drifting smoothly and independently through the palette |

The two keyboards turned out to have exactly opposite limitations, and these
are properties of the hardware rather than choices:

- On the Keychron **each of the 84 keys is addressable**, but animation is
  impossible: setting a colour writes to the controller's flash, rated for
  10,000–100,000 erase cycles, and one frame takes 69 ms. At 14 fps the
  controller's rated endurance would be spent in 12 minutes.
- On the laptop animation **costs nothing** — the zone colours live in
  ordinary system memory — but there are only four zones.

A condensed English write-up of everything that was established — including
the datasheet numbers, the decoded ACPI protocol and the dead ends — is in
[docs/FINDINGS.en.md](docs/FINDINGS.en.md). The full journals
([research-keychron.md](docs/research-keychron.md),
[research-omen.md](docs/research-omen.md)) are in Russian.

---

## Install

Full step-by-step guide: [INSTALL.en.md](INSTALL.en.md). In short:

### Keychron

```sh
sudo sh install-keychron.sh
```

Installs a udev rule so the keyboard is reachable without root. Then add
this to your wallpaper script, after `wal` has run:

```sh
sh /path/to/project/wall-hook.sh
```

**The keyboard must be connected by cable.** Backlight control over
Bluetooth is impossible: there is no control channel there at all — over USB
the keyboard declares a 64-byte feature report, over Bluetooth none.

### Laptop

```sh
sudo apt-get install acpi-call-dkms      # or your distribution's equivalent
sudo sh install-omen.sh
```

Installs a system service. After that no `sudo` is needed.

### Verify

```sh
sh check-setup.sh
```

Reports whether everything is in place and will survive a reboot.

---

## Manual control

### Keychron

```sh
python3 kbdlight.py list                       # all 21 modes
python3 kbdlight.py keys                       # key names
python3 kbdlight.py static --color '#ff3300' --brightness 12
python3 kbdlight.py effect breathing --speed 8
python3 kbdlight.py effect rainbow-wave --direction left
python3 kbdlight.py custom --map examples-wasd.json
python3 kbdlight.py wallpaper --mode scatter
python3 kbdlight.py off
```

### Laptop

```sh
sudo python3 omenlight.py caps                 # what the firmware says about zones
sudo python3 omenlight.py read                 # current colours
sudo python3 omenlight.py set '#f00' '#0f0' '#00f' '#fff'
sudo python3 omenlight.py brightness 100
sudo python3 omenlight.py animate --duration 30
```

---

## Configuration

**Keychron** — environment variables read by `wall-hook.sh`:

| Variable | Default | Meaning |
|---|---|---|
| `KBD_MODE` | `scatter` | `scatter` — whole palette scattered; `glow` — motion in a single colour |
| `KBD_EFFECT` | `sparkle` | hardware effect used by `glow` |
| `KBD_BRIGHTNESS` | `15` | brightness, 0–15 |
| `KBD_SATURATION` | `0.9` | palette saturation floor, 0–1 |
| `KBD_COLORS` | `~/.cache/wal/colors.json` | where to read the palette from |

**Laptop** — variables passed to the installer:

```sh
sudo FPS=15 MIN_TIME=1 MAX_TIME=4 BRIGHTNESS=80 sh install-omen.sh
```

---

## Why the colours get boosted

pywal's palette is chosen for a screen and is often muted. An LED emits
light rather than reflecting it: at high brightness and medium saturation it
reads as almost white, because all three channels carry a lot of energy.

```
#c7ab5f  →  saturation 0.55  →  #ffd973 = (255,217,115)  39% white — washed out
#c7ab5f  →  saturation 0.90  →  #ffbf1a = (255,191, 26)  10% white — gold
```

So the hue is preserved — that is what ties the keyboard to the picture —
while saturation is pushed close to the maximum. Brightness has its own
field in the protocol.

---

## Layout of the project

| File | Purpose |
|---|---|
| `kbdlight.py` | Keychron CLI |
| `omenlight.py` | laptop: four zones, animation |
| `wall-hook.sh` | entry point for your wallpaper script |
| `install-keychron.sh`, `install-omen.sh` | installers |
| `check-setup.sh` | checks that everything survives a reboot |
| `probe.py`, `omen-probe.py` | device and firmware reconnaissance |
| `keychron/` | HID plumbing, Keychron protocol, 84-key layout, palette |
| `omen/` | ACPI calls and the OMEN protocol |
| `experiments/` | the experiments that established the limits |
| `docs/` | research journals |

---

## Cautions

- The Keychron commands that write to the key definition, macro and game
  mode areas (`0x11`, `0x15`, `0x17`) are deliberately blocked in code.
- `probe.py scan` and `probe.py try-output` are behind explicit flags: the
  first tears down the keyboard's HID session, the second writes into what
  is very likely the Bluetooth module's bootloader channel.
- If the Keychron's lighting configuration gets confused, the keyboard has
  a factory reset: **Fn+Z+J**.
- The laptop's backlight on/off switch (usually **Fn+F4**) cannot be
  controlled from software — the firmware keeps it separately.
- The laptop is driven through `acpi_call`. This project does **not** replace
  the in-tree `hp-wmi`, so HP's own hotkeys keep working.

---

## Licence

[GPL-3.0](LICENSE).

The Keychron backlight protocol is ported from
[OpenRGB](https://gitlab.com/CalcProgrammer1/OpenRGB) (GPL-2.0-or-later).
See [AUTHORS](AUTHORS).
