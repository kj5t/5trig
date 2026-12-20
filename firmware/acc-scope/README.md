# acc-scope — FTDX10 scope capture on a Raspberry Pi Pico

The FTDX10 doesn't send its spectrum scope over USB. It does send it from the
**ACC jack** as an SPI stream, the same stream the SCU-LAN10 uses, once
something answers its heartbeat. This firmware turns a Pico (RP2040) or
Pico 2 (RP2350) into that "something" and forwards the frames to 5trig over
USB serial.

Protocol credit: [SLTPLAN/FTDX10_WF](https://github.com/SLTPLAN/FTDX10_WF).
The layout matches the FT-710's (wfview, ratmandu/YaesuWFTesting).

**Use a separate Pico.** Don't load this onto the Pico that runs your
WinKeyer firmware.

## Safety — read before wiring

- **ACC pin 8 carries 13.8 V** behind an internal fuse that needs the radio
  opened to replace. Keep it isolated. Don't probe near it with loose leads.
- **The Pico's pins are 3.3 V only.** Nobody has published the logic level
  of the ACC SPI/CNT lines. With the radio on and nothing connected, measure
  pins 4, 5, 6 and 12 to ground. If any exceeds 3.3 V, put a divider
  (e.g. 1 kΩ / 2 kΩ) or a level shifter on that line.
- Fit a **1 kΩ series resistor** in the Pico TX → ACC pin 11 line. If the CNT
  pins turn out to be swapped, it limits the current between the two outputs.
- Find the ACC **ground** pin in the FTDX10 operation manual's ACC pinout and
  check it with a meter against the chassis before connecting.

## Wiring

| ACC pin | Signal (radio side) | Pico pin |
|---|---|---|
| 4 | SPI data out | GP16 (SPI0 RX) |
| 5 | SPI clock | GP18 (SPI0 SCK) |
| 6 | SPI chip select | GP17 (SPI0 CSn) |
| 12 | CNT TX, 115200 baud | GP1 (UART0 RX) |
| 11 | CNT RX | GP0 (UART0 TX) via 1 kΩ |
| GND (see manual) | ground | any GND |
| 8 | **13.8 V — do not connect** | — |

The firmware never drives the SPI data line back to the radio.

## How it works

1. The radio sends `alive\0` on CNT once a second. The firmware echoes every
   CNT byte straight back, which is all the radio needs. A TX→RX loopback
   works too.
2. After two or three answered heartbeats, the radio starts clocking out
   4096-byte frames as SPI master, at mode 1 and about 2 MHz.
3. DMA captures each frame. CS going high marks the end of a frame.
4. Frames are sent to the PC as USB serial packets.

Frame layout (bytes):

| Offset | Content |
|---|---|
| 0–849 | Waterfall line, main receiver (inverted: 0xFF = no signal) |
| 850–1699 | Waterfall line, sub receiver (unused on FTDX10) |
| 1700–1899 | Audio FFT |
| 1900–2299 | Audio waveform |
| 2300–2899 | Sub receiver audio (unused on FTDX10) |
| 2900–4095 | Frequency and settings (not decoded yet) |

## USB packet format

```
A5 5A | type u8 | flags u8 | seq u16 LE | len u16 LE | payload[len]
```

| Type | Payload |
|---|---|
| `0x01` FRAME | raw SPI frame, exactly as received |
| `0x02` STATUS | once a second: uptime, frames captured/dropped/overlong, heartbeats, CNT bytes, min/max frame length |
| `0x03` CNT | raw bytes the radio sent on the CNT line |

`flags` bit 0 = heartbeat echo enabled. Host commands (single bytes): `E`
echo on (default), `e` echo off. Opening the port at 1200 baud reboots the
Pico into its bootloader, for reflashing.

The parser lives in `src/fivetr/spectrum/acc_link.py`.

## Building

```bash
sudo pacman -S arm-none-eabi-gcc arm-none-eabi-newlib cmake
git clone --branch 2.1.1 --depth 1 https://github.com/raspberrypi/pico-sdk ~/pico-sdk
git -C ~/pico-sdk submodule update --init lib/tinyusb

cd firmware/acc-scope
cmake -B build -DPICO_SDK_PATH=~/pico-sdk          # Pico 2: add -DPICO_BOARD=pico2
cmake --build build -j
```

Flash: hold BOOTSEL while plugging the Pico in, then copy
`build/acc_scope.uf2` to the `RPI-RP2` (or `RP2350`) drive.

## First test

Once flashed, the Pico shows up as
`/dev/serial/by-id/usb-5trig_5trig_ACC_Scope_<serial>-if00`, separate from the
keyer.

```bash
# Before wiring to the radio: should print status lines with heartbeats=0, frames=0
python scripts/acc_scope_capture.py /dev/serial/by-id/usb-5trig_5trig_ACC_Scope_*-if00

# Wired, radio on: heartbeats should climb by 1/s, then frames ~30/s
python scripts/acc_scope_capture.py PORT --hex-cnt --out ftdx10.bin --count 300
```

On exit the script lists which byte ranges change between frames, to check
against the layout table above.

| Symptom | Likely cause |
|---|---|
| `heartbeats=0`, `cnt_bytes=0` | CNT wires swapped or no ground. Swap pins 11/12 |
| `cnt_bytes` climbing but `heartbeats=0` | radio sends something other than `alive\0`. Check `--hex-cnt` |
| heartbeats OK, `frames=0` | SPI wiring, or the radio needs more than an echo |
| frames arrive, `len` ≠ 4096 | CS framing differs. Note the lengths shown |
