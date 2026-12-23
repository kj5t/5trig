"""
Application settings.

Config file location follows the XDG Base Directory Specification:
  ~/.config/5trig/config.toml   (Linux)
  ~/Library/Application Support/5trig/config.toml  (macOS)
  %APPDATA%\\5trig\\config.toml  (Windows)
"""

from __future__ import annotations

import sys
import tomllib
from dataclasses import asdict, dataclass, field
from pathlib import Path

import tomli_w
from platformdirs import user_config_dir

APP_NAME = "5trig"
APP_AUTHOR = "5tmuzak"


def _config_path() -> Path:
    config_dir = Path(user_config_dir(APP_NAME, APP_AUTHOR))
    config_dir.mkdir(parents=True, exist_ok=True)
    return config_dir / "config.toml"


# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------


@dataclass
class RadioConfig:
    """Per-radio connection settings."""
    model: str = "FT-710"          # FT-710 | FTdx-10 | FTdx-101
    port: str = "/dev/ttyUSB0"
    baud: int = 38400
    bytesize: int = 8
    parity: str = "N"
    stopbits: int = 2
    poll_interval: float = 0.1     # seconds


@dataclass
class VCATConfig:
    """Virtual CAT server settings."""
    enabled: bool = True
    host: str = "127.0.0.1"
    port: int = 4535               # avoid clashing with rigctld on 4532


@dataclass
class WaterfallConfig:
    """Waterfall display settings."""
    audio_device: str | None = None
    # When set, audio is captured via `pw-record --target=<pw_node>` instead of
    # sounddevice.  This avoids the exclusive ALSA lock that sounddevice takes
    # when opening hw:X,0 directly, which would evict PipeWire and silence the
    # monitoring path.  Set to the PipeWire node name (e.g. the
    # alsa_input.usb-... name shown by `pactl list sources short`).
    # Leave empty to use sounddevice (may break speaker monitoring on Linux).
    pw_node: str = ""
    sample_rate: int = 48000
    fft_size: int = 4096
    db_min: float = -120.0
    db_max: float = -60.0
    color_map: str = "plasma"      # plasma | inferno | turbo | grayscale
    # audio source: width of the demodulated passband to display (Hz).
    # A mono audio capture only ever contains a few kHz around the tuned
    # signal, not a wide RF span — see spectrum/range.py.
    audio_bandwidth_hz: float = 3000.0


@dataclass
class LoggingConfig:
    """QSO log settings."""
    log_dir: str = str(Path.home() / "Documents" / "5trig")
    adif_file: str = "qso_log.adi"
    udp_enabled: bool = False
    udp_host: str = "127.0.0.1"
    udp_port: int = 2333           # N1MM+/WSJT-X log port
    lotw_user: str = ""
    qrz_user: str = ""
    clublog_callsign: str = ""


@dataclass
class ContestConfig:
    """CWops CWT entry settings."""
    my_name: str = ""
    my_exchange: str = ""          # CWops number, or state/province/country if not a member
    history_file: str = ""         # cwops.txt / CWOPS_nnnn.txt


@dataclass
class ClusterConfig:
    """DX cluster connection."""
    host: str = "dxc.nc7j.com"
    port: int = 7373
    callsign: str = ""
    auto_connect: bool = False


@dataclass
class PotaConfig:
    """POTA (Parks on the Air) spot feed."""
    enabled: bool = True
    poll_interval: float = 60.0    # seconds between polls of the POTA spot API


@dataclass
class RbnConfig:
    """Reverse Beacon Network spot feed (telnet)."""
    enabled: bool = False
    host: str = "telnet.reversebeacon.net"
    port: int = 7000               # 7000 = CW/RTTY/PSK, 7001 = FT8/FT4 (much busier)
    callsign: str = ""             # login call; empty = use the station callsign


@dataclass
class CWMacro:
    """A single CW memory macro slot."""
    label: str = ""   # short button label (≤8 chars)
    text: str = ""    # CW text; {CALL} is substituted with operator callsign


def _default_macros() -> list:
    return [
        CWMacro("CQ", "CQ CQ DE {CALL} {CALL} K"),
        CWMacro("Exch", "5NN"),
        CWMacro("TU", "TU DE {CALL} K"),
        CWMacro("73", "73 GL DE {CALL} SK"),
        CWMacro("QRZ?", "QRZ? DE {CALL} K"),
        CWMacro("", ""),
        CWMacro("", ""),
        CWMacro("", ""),
    ]


@dataclass
class KeyerConfig:
    """CW keyer settings."""
    enabled: bool = False
    mode: str = "iambic_a"     # straight | iambic_a | iambic_b
    wpm: int = 20              # words per minute
    winkeyer_port: str = ""    # serial port for WinKeyer USB (e.g. /dev/ttyUSB2)
    sidetone: bool = True      # enable software sidetone
    sidetone_freq: int = 700   # sidetone frequency in Hz
    sidetone_volume: float = 0.5  # sidetone volume 0.0–1.0


@dataclass
class RemoteConfig:
    """Remote operation settings.

    client_enabled:
        When True, 5trig connects to a remote shack server instead of a
        local serial port.  The radio model shown in Settings is ignored;
        the actual model is reported by the server on connect.
    server_host:
        IP address or hostname of the shack machine (client mode only).
    server_port:
        TCP port for both client connections and the server listener.
    share_enabled:
        When True, the shack-side 5trig automatically starts the remote
        server when the radio connects (equivalent to clicking Share 📡).
    share_host:
        Bind address for the server.  ``0.0.0.0`` = all interfaces.
        Use ``127.0.0.1`` to restrict to loopback only.
    """
    client_enabled: bool = False
    server_host: str = ""
    server_port: int = 5040
    share_enabled: bool = False
    share_host: str = "0.0.0.0"
    audio_stream: bool = True       # stream audio over UDP when sharing
    audio_udp_port: int = 5041      # UDP port for Opus audio (separate from TCP control)
    audio_bitrate: int = 64_000     # Opus encoder bitrate in bps
    paddle_udp_port: int = 5042     # UDP port for low-latency paddle events
    # Client side: play the shack's audio into this PipeWire sink instead of the
    # default output, so WSJT-X can record its monitor.  Empty = default output.
    rx_audio_sink: str = ""
    # Where RX audio plays: "sink" (the sink above), "speakers" or "both".  Switchable
    # from the toolbar while running.  Ignored (speakers) when no sink is set.
    rx_audio_route: str = "sink"
    # Transmit audio (laptop -> shack).  Needs both ends configured.
    tx_audio_udp_port: int = 5043   # UDP port on the shack
    tx_audio_sink: str = ""         # shack: radio's USB sound-card playback sink (empty = off)
    tx_capture_sink: str = ""       # client: sink WSJT-X plays into, e.g. fivetr_tx (empty = off)


@dataclass
class AppConfig:
    """Top-level application configuration."""
    callsign: str = ""
    grid_locator: str = ""
    country: str = ""
    theme: str = "dark"            # dark | light
    radio: RadioConfig = field(default_factory=RadioConfig)
    vcat: VCATConfig = field(default_factory=VCATConfig)
    waterfall: WaterfallConfig = field(default_factory=WaterfallConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)
    contest: ContestConfig = field(default_factory=ContestConfig)
    cluster: ClusterConfig = field(default_factory=ClusterConfig)
    pota: PotaConfig = field(default_factory=PotaConfig)
    rbn: RbnConfig = field(default_factory=RbnConfig)
    remote: RemoteConfig = field(default_factory=RemoteConfig)
    keyer: KeyerConfig = field(default_factory=KeyerConfig)
    cw_macros: list = field(default_factory=_default_macros)


# ---------------------------------------------------------------------------
# Load / save
# ---------------------------------------------------------------------------


def _dict_to_config(d: dict) -> AppConfig:
    cfg = AppConfig()
    cfg.callsign = d.get("callsign", cfg.callsign)
    cfg.grid_locator = d.get("grid_locator", cfg.grid_locator)
    cfg.country = d.get("country", cfg.country)
    cfg.theme = d.get("theme", cfg.theme)

    if "radio" in d:
        r = d["radio"]
        cfg.radio = RadioConfig(
            model=r.get("model", cfg.radio.model),
            port=r.get("port", cfg.radio.port),
            baud=r.get("baud", cfg.radio.baud),
            bytesize=r.get("bytesize", cfg.radio.bytesize),
            parity=r.get("parity", cfg.radio.parity),
            stopbits=r.get("stopbits", cfg.radio.stopbits),
            poll_interval=r.get("poll_interval", cfg.radio.poll_interval),
        )

    if "vcat" in d:
        v = d["vcat"]
        cfg.vcat = VCATConfig(
            enabled=v.get("enabled", cfg.vcat.enabled),
            host=v.get("host", cfg.vcat.host),
            port=v.get("port", cfg.vcat.port),
        )

    if "waterfall" in d:
        w = d["waterfall"]
        cfg.waterfall = WaterfallConfig(
            audio_device=w.get("audio_device", cfg.waterfall.audio_device),
            pw_node=w.get("pw_node", cfg.waterfall.pw_node),
            sample_rate=w.get("sample_rate", cfg.waterfall.sample_rate),
            fft_size=w.get("fft_size", cfg.waterfall.fft_size),
            db_min=w.get("db_min", cfg.waterfall.db_min),
            db_max=w.get("db_max", cfg.waterfall.db_max),
            color_map=w.get("color_map", cfg.waterfall.color_map),
            audio_bandwidth_hz=w.get("audio_bandwidth_hz", cfg.waterfall.audio_bandwidth_hz),
        )

    if "logging" in d:
        lg = d["logging"]
        cfg.logging = LoggingConfig(
            log_dir=lg.get("log_dir", cfg.logging.log_dir),
            adif_file=lg.get("adif_file", cfg.logging.adif_file),
            udp_enabled=lg.get("udp_enabled", cfg.logging.udp_enabled),
            udp_host=lg.get("udp_host", cfg.logging.udp_host),
            udp_port=lg.get("udp_port", cfg.logging.udp_port),
            lotw_user=lg.get("lotw_user", cfg.logging.lotw_user),
            qrz_user=lg.get("qrz_user", cfg.logging.qrz_user),
            clublog_callsign=lg.get("clublog_callsign", cfg.logging.clublog_callsign),
        )

    if "contest" in d:
        ct = d["contest"]
        cfg.contest = ContestConfig(
            my_name=ct.get("my_name", cfg.contest.my_name),
            my_exchange=ct.get("my_exchange", cfg.contest.my_exchange),
            history_file=ct.get("history_file", cfg.contest.history_file),
        )

    if "cluster" in d:
        cl = d["cluster"]
        cfg.cluster = ClusterConfig(
            host=cl.get("host", cfg.cluster.host),
            port=cl.get("port", cfg.cluster.port),
            callsign=cl.get("callsign", cfg.cluster.callsign),
            auto_connect=cl.get("auto_connect", cfg.cluster.auto_connect),
        )

    if "pota" in d:
        p = d["pota"]
        cfg.pota = PotaConfig(
            enabled=p.get("enabled", cfg.pota.enabled),
            poll_interval=p.get("poll_interval", cfg.pota.poll_interval),
        )

    if "rbn" in d:
        r = d["rbn"]
        cfg.rbn = RbnConfig(
            enabled=r.get("enabled", cfg.rbn.enabled),
            host=r.get("host", cfg.rbn.host),
            port=r.get("port", cfg.rbn.port),
            callsign=r.get("callsign", cfg.rbn.callsign),
        )

    if "keyer" in d:
        ky = d["keyer"]
        # winkeyer_port: prefer [keyer] section; fall back to old [remote] location for migration
        wk_port = ky.get("winkeyer_port", d.get("remote", {}).get("winkeyer_port", cfg.keyer.winkeyer_port))
        cfg.keyer = KeyerConfig(
            enabled=ky.get("enabled", cfg.keyer.enabled),
            mode=ky.get("mode", cfg.keyer.mode),
            wpm=ky.get("wpm", cfg.keyer.wpm),
            winkeyer_port=wk_port,
            sidetone=ky.get("sidetone", cfg.keyer.sidetone),
            sidetone_freq=ky.get("sidetone_freq", cfg.keyer.sidetone_freq),
            sidetone_volume=ky.get("sidetone_volume", cfg.keyer.sidetone_volume),
        )

    if "remote" in d:
        rm = d["remote"]
        cfg.remote = RemoteConfig(
            client_enabled=rm.get("client_enabled", cfg.remote.client_enabled),
            server_host=rm.get("server_host", cfg.remote.server_host),
            server_port=rm.get("server_port", cfg.remote.server_port),
            share_enabled=rm.get("share_enabled", cfg.remote.share_enabled),
            share_host=rm.get("share_host", cfg.remote.share_host),
            audio_stream=rm.get("audio_stream", cfg.remote.audio_stream),
            audio_udp_port=rm.get("audio_udp_port", cfg.remote.audio_udp_port),
            audio_bitrate=rm.get("audio_bitrate", cfg.remote.audio_bitrate),
            paddle_udp_port=rm.get("paddle_udp_port", cfg.remote.paddle_udp_port),
            rx_audio_sink=rm.get("rx_audio_sink", cfg.remote.rx_audio_sink),
            rx_audio_route=rm.get("rx_audio_route", cfg.remote.rx_audio_route),
            tx_audio_udp_port=rm.get("tx_audio_udp_port", cfg.remote.tx_audio_udp_port),
            tx_audio_sink=rm.get("tx_audio_sink", cfg.remote.tx_audio_sink),
            tx_capture_sink=rm.get("tx_capture_sink", cfg.remote.tx_capture_sink),
        )

    if "cw_macros" in d:
        cfg.cw_macros = [
            CWMacro(label=m.get("label", ""), text=m.get("text", ""))
            for m in d["cw_macros"]
        ]
        # Pad to 8 slots if the file has fewer
        while len(cfg.cw_macros) < 8:
            cfg.cw_macros.append(CWMacro())

    return cfg


def load_config() -> AppConfig:
    path = _config_path()
    if not path.exists():
        return AppConfig()
    with path.open("rb") as f:
        raw = tomllib.load(f)
    return _dict_to_config(raw)


def _drop_none(d: dict) -> dict:
    """Recursively remove None values so tomli_w doesn't choke on them."""
    out = {}
    for k, v in d.items():
        if v is None:
            continue
        out[k] = _drop_none(v) if isinstance(v, dict) else v
    return out


def save_config(cfg: AppConfig) -> None:
    path = _config_path()
    d = _drop_none(asdict(cfg))
    with path.open("wb") as f:
        tomli_w.dump(d, f)
