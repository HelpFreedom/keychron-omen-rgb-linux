# Findings summary (English)

The full research journals — [research-keychron.md](research-keychron.md) and
[research-omen.md](research-omen.md) — are in Russian. This is a condensed
English version of what was established, with the numbers that matter.

---

## Keychron K3 v2 (K3E3), stock firmware

### Bluetooth cannot control the backlight

Three independent paths were tested on the device, all closed:

| Path | Result |
|---|---|
| `HIDIOCSFEATURE` → SET_REPORT on the BT control channel | `EIO`, and the HID session collapses afterwards |
| Standard LED output report `0x01` (all 32 bit patterns) | drives the indicators only, backlight untouched |
| Vendor input report `0xB1` | silent, even while backlight Fn-combos are pressed |

The descriptors say it plainly: over USB the keyboard declares a 64-byte
**feature** report; over Bluetooth it declares **none** — only a 41-byte
input report `0xB1` and a 41-byte output report `0xB2`, both vendor-defined
and undocumented.

The Fn key combinations that change the backlight generate **no HID traffic
at all**, so there is nothing to mirror.

This is not a Linux gap: no known software on any OS controls this
keyboard's backlight over Bluetooth.

### Animation is impossible

Setting arbitrary colours means command `0x13`, which writes to the
controller's flash.

Sonix SN32F248B datasheet, electrical characteristics:

```
FLASH Endurance time  TEN   Erase + Program        10K  *100K  Cycle
Page erase time       TME                          5 ms
Page Programming time TPG   1 page (64 bytes)      5 ms
```

The datasheet's 5 ms erase matches the 6.4 ms delays measured inside a live
transaction, confirming flash really is erased on every write. A full 22-packet
frame takes 68.7 ms with no artificial pacing, i.e. at most ~14 fps:

| Rate | Writes/hour | 10K budget | 100K budget |
|---|---|---|---|
| 14 fps | 50,400 | 12 minutes | 2 hours |
| 1 fps | 3,600 | 3 hours | 28 hours |
| 1/min | 60 | 21 days | 7 months |

For reference, the vendor's own software throttles itself to roughly **0.5
writes per second** while a slider is being dragged — it never streams.

Hence: one write per wallpaper change, and no animation.

### No palette in hardware either

Keychron's own protocol document lists every effect as either
"Monochrome/full colour" — meaning one host-supplied RGB value, or the
firmware's own rainbow. Two effects are marked **"Full color ONLY"**:
*a hundred flowers vie for attention* (Random colors, `0x06`) and
*spectral cycling* (Spectrum cycle, `0x08`). Neither accepts a colour.

Custom mode is per-key but static. Hardware effects do **not** read the
custom colour buffer — verified on the device.

### LED_SYNC is a dead end

Commands `0xF1`/`0xF2`/`0xF3` exist in the firmware (five deliberately
invalid commands return `0xff`, these return `0x01`), but:

- their replies carry no payload, unlike the working commands;
- all 256 values of header bytes 2, 8, 9, 10 are accepted — nothing is validated;
- colour data sent after them changes nothing;
- the documented `05 AA EE 00` handshake never arrives on the second interface;
- the vendor's own software never issues them — checked across 10 Wireshark
  captures covering every mode;
- entering the mode does **not** redirect writes to RAM: red set normally,
  then green inside the sync mode, then power cycle → green persisted.

Most plausible reading: it synchronises effect phase across several devices
(the document covers keyboard, mouse and mousepad), not colour streaming.

---

## HP OMEN 17-ck0xxx

### The protocol, read from the machine's own ACPI tables

Entry point: GUID `5FB7F034-2C63-45E9-BE91-3D44E2C707E4`, mapped by `_WDG`
to method `WMAA`.

```
Method (WMAA, 3, Serialized)          // (instance, method id, buffer)
{ Acquire (MUTZ, 0xFFFF); Local0 = HWMC (Arg1, Arg2); Release (MUTZ); Return (Local0) }
```

Input buffer layout, from `HWMC`:

```
0x00  DWORD  signature     0x55434553
0x04  DWORD  command       0x00020009 for the backlight
0x08  DWORD  command type
0x0C  DWORD  data size
0x10  ...    data
```

The second argument to `WMAA` selects the response size:
`1→0, 2→4, 3→128, 4→1024, 5→4096` bytes. Zone work needs 128, so method id 3.

Response: bytes 0–3 are `PASS` or `FAIL`, 4–7 the return code, then the data.

Command types in group `0x00020009`:

| Type | Method | Function |
|---|---|---|
| `0x01` | `LM01` | capability query |
| `0x02` | `LM02` | read zone colours |
| `0x03` | `LM03` | write zone colours |
| `0x04` | `LM04` | read brightness (0–100) |
| `0x05` | `LM05` | write brightness |
| — | `LM06`, `LM07` | empty stubs |

**There are no hardware animations** — the `ANIM_GET`/`ANIM_SET` commands
that other drivers expect simply do not exist in this firmware.

`LM03` copies input bytes `0x19..0x24` (25–36) into a 12-byte buffer and
writes it to `LRGB` and `BRGB`, then sets `LCMC = One`. It reads nothing else
from the input, so a synthetic buffer needs only those 12 bytes filled.

### Why animation is free here

```
Field (H2RA, AnyAcc, NoLock, Preserve)
    Offset (0xEE3),  LRGB,  96,      // 96 bits = 12 bytes = 4 zones × RGB
    Offset (0xEF0),  BRGB,  96,
                     LBRT,   8       // brightness
OperationRegion (H2RA, SystemMemory, 0xFE400000, 0x1000)
```

The zone colours live in **ordinary system memory**, not flash. Writing is a
shared-buffer write plus a flag the EC picks up, so the endurance argument
that rules out animation on the Keychron does not apply.

### Keyboard type detection

`LM01` reports four-zone support as:

```
If (^^PC00.LPCB.EC0.KBT0 == 0x02) { Local1 = One } Else { Local1 = Zero }
answer[0] = Local1 | (0x03 << 1)
```

`KBT0` is an EC register at offset `0xE2`
(`OperationRegion (ERAM, EmbeddedControl, Zero, 0xFF)`); `0x02` means the
four-zone keyboard.

### A false lead worth recording

Searching the raw DSDT for four-letter names produced `BKBB`, `KBBL`, `RGBC`,
`LEDM` and others, which looked like proof of RGB support. They were
**coincidences** — four-byte sequences matching that pattern occur by chance
in 363 KB of binary. The only real object among them, `CRGB`, turned out to
be a USB port device. The genuine names appeared only after decompiling with
`iasl`.

### Why acpi_call rather than a kernel module

The mainline patch adding this to `hp-wmi` was still under review as of
March 2026. The out-of-tree options either replace the in-tree `hp-wmi`
(`hp-omen-wmi`, whose author warns it may crash the machine, and whose
capability table hardcodes `fourzone = true` with no model check) or require
blacklisting `hp-wmi` entirely (`omen-rgb-keyboard`), losing HP's hotkeys.

`acpi_call` replaces nothing, is packaged by most distributions, and unloads
with a single command.
