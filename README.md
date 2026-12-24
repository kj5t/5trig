# 5trig

**Cross-platform Yaesu transceiver control**  
Python · PySide6 · asyncio · pyqtgraph

Primary target: Arch-based Linux (Manjaro, EndeavourOS, Arch). Also runs on macOS and Windows.

---

## Supported Radios

| Radio | CAT Port |
|---|---|
| Yaesu FT-710 AESS | USB-B → `/dev/ttyUSB0` |
| Yaesu FTdx-10 | USB-B → `/dev/ttyUSB0` |
| Yaesu FTdx-101D / MP | USB-B → `/dev/ttyUSB0` |

Note: 5trig has no waterfall or band scope. None of these radios send real-time
spectrum data over the serial CAT port; that needs the separate SCU-LAN network
interface, which 5trig does not support. The middle of the window shows the
DX cluster, POTA and RBN spot lists instead.

---|---|---|
| Yaesu FT-710 AESS | USB-B → `/dev/ttyUSB0` | Audio FFT (USB audio) |
| Yaesu FTdx-10 | USB-B → `/dev/ttyUSB0` | Audio FFT (USB audio) |
| Yaesu FTdx-101D / MP | USB-B → `/dev/ttyUSB0` | Audio FFT (USB audio) |

Note: none of these radios expose real-time spectrum/band-scope sweep data
over the serial CAT port — Yaesu's CAT command set only lets you *configure*
the on-radio scope display, not read its samples. Real spectrum streaming
requires the separate SCU-LAN network interface, which 5trig does not
currently support. The waterfall is always driven from an audio FFT of the
receive passband.

---

## Features (MVP)

- **Frequency control** — VFO A/B cards with direct entry, wheel-over-a-digit tuning (scroll on the kHz digit to move 1 kHz, on the tens digit to move 10 Hz, …), click-to-tune and a band strip
- **Split operation** — one-click **SPLIT** (receive on VFO-A, transmit on VFO-B) with RX/TX badges and a red TX highlight on the transmitting VFO, **A=B** and **A⇄B**, and TX-offset shortcuts (−5 −1 +1 +2 +3 +5 +10 kHz from RX) for working a DX pileup. Works from a remote client too, and from WSJT-X / Hamlib (`S`, `I`, `i`)
- **Mode control** — LSB/USB/CW/CW-R/AM/FM/RTTY/DATA/C4FM buttons
- **Receive filter** — IF width (per-mode table), NAR and IF shift, local or over the remote link (FTdx-10; the row is hidden for radios that don't report it)
- **RX audio routing** — on a remote client, the toolbar switches the shack's audio between the WSJT-X sink, the speakers (CW) and both, without restarting
- **Spot lists** — DX cluster, POTA and RBN spots in tabs in the middle of the window; click a spot to tune to it
- **Virtual CAT server** — one TCP port (default `127.0.0.1:4535`) that speaks both the Hamlib **rigctld** protocol ("Hamlib NET rigctl" in WSJT-X, JS8Call, fldigi) and Kenwood TS-2000 → works with WSJT-X, JS8Call, fldigi, Log4OM
- **Remote operation** — run WSJT-X on a laptop while the radio sits on another computer: CAT, receive audio and transmit audio travel through 5trig, no remote desktop needed (see [Remote operation](#remote-operation-wsjt-x-on-a-laptop-radio-in-the-shack))
- **QSO log** — Quick-entry form, ADIF r/w, UDP broadcast to N1MM+/WSJT-X/Log4OM
- **DX cluster** — DX Spider telnet client with band/mode filter and click-to-tune

---

## Installation

### Arch / Manjaro (recommended)

```bash
# Install system Python and Qt
sudo pacman -S python python-pip qt6-base

# Create a virtual environment
python -m venv ~/.venvs/5trig
source ~/.venvs/5trig/bin/activate

# Install 5trig
pip install -e /path/to/5trig
```

### Any Linux / macOS / Windows

```bash
pip install -e ".[dev]"
```

### Serial port permissions (Linux)

Your user must be in the `uucp` (Arch) or `dialout` (Debian/Ubuntu) group:

```bash
# Arch / Manjaro
sudo usermod -aG uucp $USER
# Log out and back in, then verify:
groups | grep uucp
```

---

## Running

```bash
5trig
# or
python -m fivetr.main
```

---

## TX power

The **TX power** control under the meters sets the radio's RF power (5 W up to the radio's maximum):
drag the slider (it applies when you let go) or use the ±5 / ±10 W buttons. The scroll wheel is
ignored on purpose. It works through the remote link too.

## Remote: keep both ends on the same version

Split, A=B, A⇄B and power need the shack's 5trig to be as new as the client. An older shack drops
those commands without any error, so a client now checks what the shack announced when it connected and
says "the shack's 5trig is too old" in the status bar instead of lighting the button. Split changes are also
checked against the radio's answer: if it doesn't confirm within a couple of seconds you get a warning and
the button goes back to the radio's real state.

## Tuning dial

The knob beside the VFO cards spins the selected VFO (A or B): drag around the rim, scroll, or use
the arrow keys when it has focus (Shift = ×10). The step chips under it set Hz per click
(10 Hz to 1 kHz).

## CWT contest panel

**Contest** in the toolbar (or `Ctrl+K`) switches to the CWT layout: the spot lists on the left and a large entry panel on the right. The mode row and the QSO Log dock step aside to give the log room. Open the **⋯** menu once and choose the history file:
pick the CWops list (`cwops.txt` / `CWOPS_nnnn.txt`, the same file yfktest uses), then enter what
you send in **I send**.

- Type the call; name and number fill in from the history file. Typing over a field keeps your value.
- **Space** moves to the next field, **Enter** logs, **Esc** wipes the entry.
- Dupes (same call and band) are flagged while you type and score nothing.
- Score is QSOs × different calls worked, shown live. **New session** starts the next CWT; a restart
  within three hours continues the last one.
- QSOs also go into the normal ADIF log (with `CONTEST_ID`, `SRX_STRING`, `STX_STRING`), and
  **Export ADIF…** and **Export Cabrillo…** (in the ⋯ menu) write just this session's QSOs.

## Small screens

The window can be shrunk to 820×500. Below about 1100 px wide the dial loses its step chips, below 1000 px
the meters hide, and on short windows the CW tray and the QSO Log dock fold away (View > QSO Log
brings it back). Anything that still doesn't fit scrolls instead of being cut off.

## Split and VFO shortcuts

| Action | Button | Shortcut |
|---|---|---|
| Split on/off | **SPLIT** | `Ctrl+S` |
| Copy A → B | **A=B** | `Ctrl+E` |
| Swap A ⇄ B | **A⇄B** | `Ctrl+J` |
| TX up / down 1 kHz (split on) | — | `Ctrl+Up` / `Ctrl+Down` |

Safety: if VFO-B is on a different band than VFO-A when you switch split on, 5trig copies A into B first so you never transmit on a stale band.
Choosing a band or a cluster/POTA/RBN spot while split is on moves both VFOs to the new frequency; set the offset again afterwards.

## Configuration

Settings are stored at `~/.config/5trig/config.toml` (XDG).

Open the Settings dialog via **File → Settings** or `Ctrl+,`.

Key settings:
- **Radio Model** — FT-710 / FTdx-10 / FTdx-101
- **Serial Port** — `/dev/ttyUSB0` (check `ls /dev/ttyUSB*` after plugging in)
- **Baud Rate** — match radio's CAT RATE menu setting (default 38400)
- **Virtual CAT port** — default 4535 (chosen so it does not clash with a real `rigctld` on 4532)

### Pointing WSJT-X to 5trig virtual CAT

In WSJT-X Settings → Radio:
- Rig: **Hamlib NET rigctl**
- Network Server: `127.0.0.1:4535`
- PTT method: **CAT**
- Mode: **Data/Pkt**
- Split Operation: **Rig** or **Fake It** both work. 5trig's split is always receive on VFO-A / transmit on VFO-B

Programs that only offer a Kenwood TS-2000 can use the same port: Rig **Kenwood TS-2000**, network `127.0.0.1:4535`.
5trig tells the two dialects apart from the first command a client sends.

The virtual CAT server is controlled by `[vcat] enabled` in `config.toml` (or the **Virtual CAT** tab in Settings).

## Remote operation: WSJT-X on a laptop, radio in the shack

You can run WSJT-X on one computer while the radio is connected to another, with no remote-desktop session.
One copy of 5trig runs at the shack and shares the radio; a second copy runs on the laptop, and WSJT-X talks to that.

```
  LAPTOP                                              SHACK
  ┌────────┐                ┌──────────────┐          ┌──────────────┐          ┌───────┐
  │ WSJT-X │◄── rigctld ───►│ 5trig        │◄── TCP ─►│ 5trig        │◄── CAT ─►│ Radio │
  │        │   127.0.0.1    │ (client)     │   5040   │ (Share on)   │   USB    │       │
  │        │     :4535      │              │          │              │          │       │
  │        │◄─ fivetr_rx ◄──│              │◄─ UDP ───│              │◄─ audio ─│       │
  │        │                │              │   5041   │              │  (USB    │       │
  │        │─► fivetr_tx ──►│              │── UDP ──►│              │──codec)─►│       │
  └────────┘                └──────────────┘   5043   └──────────────┘          └───────┘
              receive audio: UDP 5041 (Opus)      transmit audio: UDP 5043 (raw PCM)
```

### Requirements

- 5trig on both machines (same version).
- **PipeWire** on both machines, with the `pw-play` and `pw-record` tools (Arch/Manjaro package `pipewire-audio`) and `pactl` (`libpulse`).
- The `opuslib` Python package (installed with 5trig; needs the system `libopus`) for receive audio.
- An accurate clock on the laptop. FT8 and FT4 need it within about a second; make sure NTP is on (`timedatectl` should say `System clock synchronized: yes`).

### Ports

| Port | Protocol | Direction | Purpose |
|---|---|---|---|
| 4535 | TCP, `127.0.0.1` only | WSJT-X → laptop 5trig | Virtual CAT (rigctld / Kenwood) |
| 5040 | TCP | laptop → shack | 5trig control link: CAT, state, PTT |
| 5041 | UDP | shack → laptop | Receive audio (Opus) |
| 5042 | UDP | laptop → shack | CW paddle events |
| 5043 | UDP | laptop → shack | Transmit audio (raw 16-bit PCM, 48 kHz) |

### Security

**Anyone who can reach port 5040 can key your transmitter.** There is no password.
- Use it on your home LAN only. **Never forward these ports on your router.**
- Away from home, connect through a VPN (WireGuard, Tailscale) or an SSH tunnel and point the client at the tunnel address.
- Transmit audio is accepted only from IP addresses of currently connected 5trig clients, and is passed to the radio only while PTT is on (plus a half-second tail). That keeps stray packets off the air, but an IP address is not authentication.
- If the last client disconnects while transmitting, the shack releases PTT.
- To restrict the shack to loopback (for an SSH tunnel), set **Bind address** to `127.0.0.1` in Settings → Remote.

### 1. Radio settings (Yaesu FTdx-10)

These are the settings that were needed for transmit audio over USB. Menu names are as they appear on the radio; see the FTdx-10 manual for where to find them.

| Setting | Value | Why |
|---|---|---|
| Operating mode | **DATA-U** (DATA-USB) | In plain USB the radio modulates from the microphone and ignores USB audio |
| **DATA MOD SOURCE** | **REAR** | Takes DATA-mode modulation from the rear-panel/USB audio path |
| **REAR SELECT** | **USB** | Makes "REAR" mean the USB audio codec rather than the rear DATA jack. **If this is wrong, PTT keys the radio but there is no power output** |
| CAT RATE | matches the baud rate in 5trig Settings (default 38400) | Serial control |

If the radio keys but shows no output power, check **REAR SELECT** first.

### 2. The shack computer

1. Plug the radio in over USB and make sure its CAT port and USB sound card both show up.
2. Find the radio's sound-card sink:
   ```bash
   pactl list short sinks | grep -i usb
   ```
   (on an FTdx-10 it is named like `alsa_output.usb-BurrBrown_from_Texas_Instruments_USB_AUDIO_CODEC-00.analog-stereo`)
3. In 5trig → Settings → Remote, under **Server Mode**:
   - **Radio TX audio sink**: the sink name from step 2. Leave it empty to disable remote transmit audio.
   - **TX audio UDP port**: 5043 (default).
   - Optionally tick auto-start sharing.
4. Connect the radio, then switch **Share 📡** on.
   The status bar shows `📡 Sharing: <ip>:5040 + audio UDP:5041 + TX audio UDP:5043`.
   If it shows `⚠ no TX audio`, the sink name is wrong or missing.
5. For the receive audio stream, give 5trig the radio's USB capture device (Settings → Waterfall tab: audio device).

### 3. The laptop

1. Create the two virtual audio devices:
   ```bash
   scripts/wsjtx-audio.sh up        # creates fivetr_rx ("5trig-RX") and fivetr_tx ("5trig-TX")
   scripts/wsjtx-audio.sh status
   ```
   They disappear when PipeWire restarts; run `up` again after a reboot. Do not run `down` while 5trig or WSJT-X is using them.
2. In 5trig → Settings → Remote, under **Client Mode**:
   - tick the client option and set **Shack server IP / host** and port 5040,
   - **Play shack audio into PipeWire sink**: `fivetr_rx`,
   - **Send audio from PipeWire sink (TX)**: `fivetr_tx`.
3. Make sure **Virtual CAT** is enabled (Settings → Virtual CAT, port 4535).
4. Start 5trig and connect. The status bar should show `🛰 Remote: <shack>:5040` and `vCAT: 127.0.0.1:4535`.
   A `⚠` warning for RX or TX audio means a sink name could not be found.

> **Editing `config.toml` by hand:** close 5trig first. It writes its settings back when it exits and will overwrite your edit.

### 4. WSJT-X settings

| Where | Setting | Value |
|---|---|---|
| Radio | Rig | **Hamlib NET rigctl** |
| Radio | Network Server | `127.0.0.1:4535` |
| Radio | PTT Method | **CAT** |
| Radio | Mode | **Data/Pkt** |
| Radio | Split Operation | **None** |
| Audio | Input | **Monitor of 5trig-RX** |
| Audio | Output | **5trig-TX** |
| Audio | Output channel | Mono |
| Radio | Transmit audio source | Rear/Data |

Press **Test CAT**: it should turn green and the frequency should follow the radio.

### 5. First transmit

1. Use a dummy load at about 5 W.
2. Press **Tune**. Adjust WSJT-X's **Pwr** slider (and, if needed, the radio's USB audio level) until the ALC barely moves. FT8 needs a clean signal; do not drive it into ALC.
3. Check the radio shows output power and a clean waveform before going on the air.

### Troubleshooting

Both programs log what they do. Start 5trig from a terminal to see it. For each transmit, both ends print a line such as
`TX audio over finished: sent 123 packets (2.5 s), peak level 13106/32767`.

| Symptom | Likely cause and fix |
|---|---|
| WSJT-X: "Connection refused" on `127.0.0.1:4535` | The virtual CAT server is off. Enable it (Settings → Virtual CAT, or `[vcat] enabled = true` in `config.toml` with 5trig closed). In client mode it starts only after 5trig has connected to the shack. |
| Test CAT is green but changing band in WSJT-X does not move the radio | Split Operation is not None. Set it to **None**. |
| No decodes, level meter flat | `⚠ no RX audio` in the status bar, usually a typo in the sink name. Check `scripts/wsjtx-audio.sh status` and that WSJT-X's input is "Monitor of 5trig-RX". 5trig plays nothing rather than falling back to your speakers. |
| `⚠ TX audio not available: the shack is not offering it` | The shack's **Radio TX audio sink** is empty or missing, or the shack is running an older 5trig. Fix it and restart **Share**. |
| Radio keys (TX light) but no power output | Check the radio first: mode **DATA-U**, **DATA MOD SOURCE = REAR**, **REAR SELECT = USB**. |
| Log: `TX audio was silent: nothing is playing into 'fivetr_tx'` | WSJT-X is not playing into the TX sink. Re-select Output "5trig-TX" in WSJT-X → Settings → Audio. |
| Shack log: `TX audio ... dropped: not a connected 5trig client` | The packets come from an address other than the laptop's connected one (NAT, VPN, a second network card). |
| Shack log: `TX audio ... dropped: the radio is not keyed` | No PTT request reached the shack. Check PTT Method is CAT and the control link is up. |
| Decodes show a large time offset (DT) | Fix the laptop clock (NTP). |

---

## Development

```bash
pip install -e ".[dev]"
pytest          # run tests
ruff check .    # lint
mypy src/       # type check
```

---

## Architecture

```
src/fivetr/
├── cat/          CAT engine — serial I/O + per-model command sets
├── vcat/         Virtual CAT TCP server (Hamlib rigctld + Kenwood TS-2000)
├── remote/       Shack server / laptop client, RX and TX audio over UDP
├── spectrum/     Waterfall — audio FFT and CAT scope sources
├── logging/      ADIF log, UDP broadcast
├── cluster/      DX Spider telnet client
├── config/       TOML settings, XDG paths
└── ui/           PySide6 main window and widgets
```

---

## Roadmap

- [ ] RIT/XIT controls
- [ ] Memory channel manager
- [ ] Macro / CW keyer
- [ ] LoTW / QRZ.com QSL upload
- [x] POTA spot integration
- [ ] AUR PKGBUILD package

---

## License

GPL-3.0-or-later
