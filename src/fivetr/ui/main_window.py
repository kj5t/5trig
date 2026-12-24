"""
Main application window.

Wires together: CAT radio, virtual CAT server, QSO log and the DX cluster / POTA / RBN spot lists.
Uses qasync to bridge asyncio with the Qt event loop.
"""

from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal, Slot
from PySide6.QtGui import QAction, QColor, QKeySequence, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDockWidget,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStatusBar,
    QTabWidget,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..cat import FT710, FTdx10, FTdx101, CATRadio, RadioEvent, RadioState
from ..cluster.client import ClusterClient
from ..cluster.spot import DXSpot
from ..config.settings import AppConfig, load_config, save_config
from ..control import ControlServer
from ..logging.adif import ADIFLog
from ..logging.udp_log import UDPDestination, UDPLogger
from ..keyer.sidetone import SidetoneGenerator
from ..keyer.winkeyer import WinKeyer
from ..pota.client import PotaClient
from ..pota.spot import PotaSpot
from ..rbn.client import RbnClient
from ..rbn.spot import RbnSpot
from ..remote.audio import ROUTE_BOTH, ROUTE_SINK, ROUTE_SPEAKERS, AudioUDPClient
from ..remote.client import RemoteRadio
from ..remote.server import RemoteServer
from ..remote.txaudio import TxAudioSender, TxGate
from ..spectrum.scope_audio import AudioScopeSource
from ..vcat.server import VCATServer

from . import theme
from .band_panel import BandPanel
from .cluster_panel import ClusterPanel
from .cw_keyboard import CWKeyboard
from .filter_panel import FilterPanel
from .keyer_widget import KeyerWidget
from .macro_widget import MacroWidget
from .contest_panel import ContestPanel
from .log_panel import LogPanel
from .power_control import PowerControl
from .meter_widget import MeterWidget
from .tx_meter_panel import TxMeterPanel
from .mode_buttons import ModePanel
from .pota_panel import PotaPanel
from .rbn_panel import RbnPanel
from .settings_dialog import SettingsDialog
from .vfo_panel import VfoPanel, b_needs_sync
from ..cat.base import Meters, Mode, VFO
from ..keyer.keyer import CWKeyer

logger = logging.getLogger(__name__)

# CW element sequence per character
_CW_ELEMENTS: dict[str, str] = {
    'A': '.-',    'B': '-...',  'C': '-.-.',  'D': '-..',
    'E': '.',     'F': '..-.',  'G': '--.',   'H': '....',
    'I': '..',    'J': '.---',  'K': '-.-',   'L': '.-..',
    'M': '--',    'N': '-.',    'O': '---',   'P': '.--.',
    'Q': '--.-',  'R': '.-.',   'S': '...',   'T': '-',
    'U': '..-',   'V': '...-',  'W': '.--',   'X': '-..-',
    'Y': '-.--',  'Z': '--..',
    '0': '-----', '1': '.----', '2': '..---', '3': '...--',
    '4': '....-', '5': '.....', '6': '-....', '7': '--...',
    '8': '---..', '9': '----.',
    '.': '.-.-.-', ',': '--..--', '?': '..--..', "'": '.----.',
    '!': '-.-.--', '/': '-..-.',  '(': '-.--.',  ')': '-.--.-',
    '&': '.-...',  ':': '---...', ';': '-.-.-.', '=': '-...-',
    '+': '.-.-.',  '-': '-....-', '_': '..--.-', '"': '.-..-.',
    '$': '...-..-','@': '.--.-.',
}


_RADIO_CLASSES: dict[str, type[CATRadio]] = {
    "FT-710": FT710,
    "FTdx-10": FTdx10,
    "FTdx-101": FTdx101,
}

def _generate_cw_events(text: str, wpm: int) -> list[tuple[bool, float]]:
    """Generate (key_down, duration_ms) events for CW macro sidetone simulation.

    Breaks *text* into dit/dah elements and calculates timing from *wpm*
    (dit unit = 1200 / wpm ms).  The remote client uses this to produce
    realistic CW sidetone and TX LED during macro playback when the shack
    WinKeyer's breakin bit isn't available.
    """
    unit = 1200.0 / wpm
    events: list[tuple[bool, float]] = []

    for i, ch in enumerate(text.upper()):
        if ch == ' ':
            if events:
                events.append((False, 6 * unit))
            continue

        elems = _CW_ELEMENTS.get(ch)
        if elems is None:
            continue

        for e in elems:
            events.append((True, unit if e == '.' else 3 * unit))
            events.append((False, unit))

        if i < len(text) - 1 and text[i + 1] != ' ':
            events.append((False, 2 * unit))

    return events


class MainWindow(QMainWindow):
    """5trig main application window."""

    # Internal signals for thread-safe UI updates
    _state_changed = Signal(object)          # RadioState
    _spot_received = Signal(object)          # DXSpot
    _pota_spot_received = Signal(object)     # PotaSpot
    _rbn_spot_received = Signal(object)      # RbnSpot
    _connection_changed = Signal(bool)       # connected?
    _key_state = Signal(bool)                # key down/up — crosses WinKeyer thread→main thread

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("5trig — Yaesu Control")
        self.setMinimumSize(820, 500)
        self._short = False        # window is short: CW tray folded away

        self._config = load_config()
        self._radio: CATRadio | RemoteRadio | None = None
        self._vcat: VCATServer | None = None
        self._audio_scope: AudioScopeSource | None = None
        self._remote_server: RemoteServer | None = None
        self._audio_udp_client: AudioUDPClient | None = None
        self._tx_audio_sender: TxAudioSender | None = None
        self._winkeyer: WinKeyer | None = None
        self._keyer: CWKeyer | None = None
        self._sidetone: SidetoneGenerator | None = None
        self._cluster: ClusterClient | None = None
        self._pota: PotaClient | None = None
        self._rbn: RbnClient | None = None
        self._adif_log: ADIFLog | None = None
        self._udp_logger = UDPLogger()
        self._macro_task: asyncio.Task | None = None
        self._keyboard_cw_queue: asyncio.Queue[str] = asyncio.Queue()
        self._keyboard_cw_task: asyncio.Task | None = None
        self._keyboard_sideline_active = False

        self._setup_logging_backend()
        self._build_ui()
        self._connect_signals()
        self._apply_dark_theme()

        # State poll timer (updates UI from radio state periodically)
        self._ui_timer = QTimer(self)
        self._ui_timer.setInterval(100)
        self._ui_timer.timeout.connect(self._on_ui_timer)

        # Auto-connect in remote client mode
        if self._config.remote.client_enabled:
            QTimer.singleShot(0, lambda: self._connect_btn.setChecked(True))

        # POTA spot feed is independent of radio connection — start once the
        # asyncio event loop is running (not yet the case here in __init__).
        if self._config.pota.enabled:
            QTimer.singleShot(0, lambda: asyncio.ensure_future(self._start_pota()))
        if self._config.rbn.enabled:
            QTimer.singleShot(0, lambda: asyncio.ensure_future(self._start_rbn()))

        # Local command-line control (5trig-ctl) — same reason: needs the running loop.
        self._control: ControlServer | None = None
        QTimer.singleShot(0, lambda: asyncio.ensure_future(self._start_control()))

    def _show_error(self, title: str, text: str) -> None:
        """Non-blocking error dialog.

        A modal exec() inside a coroutine starts a nested Qt loop, which qasync cannot
        re-enter — it wedges the asyncio loop (and with it 5trig-ctl and all network I/O).
        """
        box = QMessageBox(QMessageBox.Icon.Critical, title, text, QMessageBox.StandardButton.Ok, self)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        box.open()

    async def _start_control(self) -> None:
        try:
            self._control = ControlServer(self)
            await self._control.start()
        except OSError as e:
            logger.error("Control socket failed to start: %s", e)
            self._control = None

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        self._build_toolbar()
        self._build_central_widget()
        self._build_dock_panels()
        self._build_status_bar()
        self._build_menu()

    def _build_toolbar(self) -> None:
        tb = QToolBar("Main", self)
        tb.setMovable(False)
        self.addToolBar(tb)

        self._connect_btn = QPushButton("⚡ Connect")
        self._connect_btn.setCheckable(True)
        self._connect_btn.setObjectName("connectBtn")
        self._connect_btn.toggled.connect(self._on_connect_toggle)
        tb.addWidget(self._connect_btn)

        tb.addSeparator()

        self._ptt_btn = QPushButton("🔴 PTT")
        self._ptt_btn.setCheckable(True)
        self._ptt_btn.setEnabled(False)
        self._ptt_btn.setObjectName("pttBtn")
        self._ptt_btn.toggled.connect(self._on_ptt_toggle)
        tb.addWidget(self._ptt_btn)

        tb.addSeparator()

        # Share button — shack side only; starts the remote server
        self._share_btn = QPushButton("📡 Share")
        self._share_btn.setCheckable(True)
        self._share_btn.setEnabled(False)   # enabled once radio is connected
        self._share_btn.setToolTip(
            "Share this radio over the network so a remote 5trig client can connect"
        )
        self._share_btn.setObjectName("shareBtn")
        self._share_btn.toggled.connect(self._on_share_toggle)
        tb.addWidget(self._share_btn)

        tb.addSeparator()

        # Where the shack's audio plays (remote client only): into the WSJT-X sink,
        # out of the speakers (CW), or both.  Switchable without reconnecting.
        tb.addWidget(QLabel(" 🔊 RX audio "))
        self._audio_route = QComboBox()
        for label, route in (("WSJT-X sink", ROUTE_SINK), ("Speakers", ROUTE_SPEAKERS),
                             ("Both", ROUTE_BOTH)):
            self._audio_route.addItem(label, route)
        self._audio_route.setEnabled(False)
        self._audio_route.setToolTip("Where to play the shack's receive audio")
        self._audio_route.activated.connect(self._on_audio_route)
        tb.addWidget(self._audio_route)

        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        tb.addWidget(spacer)
        self._contest_btn = QPushButton("🏆 Contest")
        self._contest_btn.setCheckable(True)
        self._contest_btn.setToolTip("CWT contest layout: big entry panel beside the spots   (Ctrl+K)")
        self._contest_btn.toggled.connect(lambda on: self._contest_act.setChecked(on))
        tb.addWidget(self._contest_btn)

    def _build_central_widget(self) -> None:
        # The content scrolls rather than forcing the window taller or wider than the screen.
        central = QWidget()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(central)
        self.setCentralWidget(scroll)
        v_layout = QVBoxLayout(central)
        v_layout.setContentsMargins(8, 8, 8, 8)
        v_layout.setSpacing(8)

        # Top band: both VFOs with the split controls, meters on the right
        top = QHBoxLayout()
        top.setSpacing(8)

        self._vfo_panel = VfoPanel()
        self._vfo_panel.freq_entered.connect(self._on_freq_entered)
        self._vfo_panel.split_toggled.connect(self._on_split_toggled)
        self._vfo_panel.copy_requested.connect(self._on_copy_a_to_b)
        self._vfo_panel.swap_requested.connect(self._on_swap_vfos)
        self._vfo_panel.tx_freq_requested.connect(self._on_tx_freq_requested)
        self._vfo_panel.dial_tuned.connect(self._on_dial_tuned)
        # Spinning the dial fires faster than CAT can follow: remember the target and send
        # only the latest value every few tens of milliseconds.
        self._dial_target: dict[VFO, int] = {}
        self._dial_last: dict[VFO, tuple[int, float]] = {}
        self._dial_timer = QTimer(self)
        self._dial_timer.setSingleShot(True)
        self._dial_timer.setInterval(40)
        self._dial_timer.timeout.connect(self._flush_dial)
        top.addWidget(self._vfo_panel, 1)

        meters = QFrame()
        self._meters_card = meters
        meters.setObjectName("card")
        meters.setFixedWidth(340)
        m_layout = QVBoxLayout(meters)
        m_layout.setContentsMargins(10, 8, 10, 8)
        m_layout.setSpacing(6)
        self._smeter = MeterWidget(Meters.SMETER)
        m_layout.addWidget(self._smeter)
        # TX power / SWR / ALC (peak-held SWR with high-SWR banner)
        self._tx_meters = TxMeterPanel()
        m_layout.addWidget(self._tx_meters)
        self._power_ctl = PowerControl()
        self._power_ctl.power_requested.connect(self._on_power_requested)
        m_layout.addWidget(self._power_ctl)
        top.addWidget(meters)
        v_layout.addLayout(top)

        # Control strip: mode, band and receive filter
        controls = QFrame()
        controls.setObjectName("card")
        c_layout = QVBoxLayout(controls)
        c_layout.setContentsMargins(10, 6, 10, 6)
        c_layout.setSpacing(4)
        self._mode_panel = ModePanel()
        self._mode_panel.mode_selected.connect(self._on_mode_selected)
        c_layout.addWidget(self._mode_panel)
        self._band_panel = BandPanel()
        self._band_panel.band_selected.connect(self._tune_to)
        c_layout.addWidget(self._band_panel)
        # Receive filter (hidden unless the radio reports it)
        self._filter_panel = FilterPanel()
        self._filter_panel.width_selected.connect(self._on_filter_width)
        self._filter_panel.narrow_toggled.connect(self._on_filter_narrow)
        self._filter_panel.shift_changed.connect(self._on_filter_shift)
        c_layout.addWidget(self._filter_panel)
        v_layout.addWidget(controls)

        # Spots: DX cluster, POTA and RBN lists fill the middle; click a spot to tune to it
        self._cluster_panel = ClusterPanel()
        self._cluster_panel.tune_to.connect(self._tune_to)
        self._pota_panel = PotaPanel()
        self._pota_panel.tune_to.connect(self._tune_to)
        self._rbn_panel = RbnPanel()
        self._rbn_panel.tune_to.connect(self._tune_to)
        self._spot_tabs = QTabWidget()
        self._spot_tabs.addTab(self._cluster_panel, "DX Cluster")
        self._spot_tabs.addTab(self._pota_panel, "POTA Spots")
        self._spot_tabs.addTab(self._rbn_panel, "RBN Spots")
        # Spots on the left; in contest mode the CWT entry panel joins them on the right
        self._contest_panel = ContestPanel(
            self._adif_log or self._get_adif_log(), self._config.contest,
            self._config.callsign, self._udp_logger,
        )
        self._contest_panel.config_changed.connect(lambda: save_config(self._config))
        self._contest_panel.hide()
        self._main_split = QSplitter(Qt.Orientation.Horizontal)
        self._main_split.setChildrenCollapsible(False)
        self._main_split.addWidget(self._spot_tabs)
        self._main_split.addWidget(self._contest_panel)
        self._main_split.setStretchFactor(0, 3)
        self._main_split.setStretchFactor(1, 2)
        v_layout.addWidget(self._main_split, 1)

        # CW tray: keyer, macros and keyboard, collapsible to give the spot lists room
        self._cw_toggle = QToolButton()
        self._cw_toggle.setObjectName("trayToggle")
        self._cw_toggle.setCheckable(True)
        self._cw_toggle.setChecked(True)
        self._cw_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self._cw_toggle.toggled.connect(self._on_cw_tray_toggled)
        v_layout.addWidget(self._cw_toggle, 0, Qt.AlignmentFlag.AlignLeft)

        self._cw_tray = QWidget()
        t_layout = QVBoxLayout(self._cw_tray)
        t_layout.setContentsMargins(0, 0, 0, 0)
        t_layout.setSpacing(4)
        self._keyer_widget = KeyerWidget()
        self._keyer_widget.settings_changed.connect(self._on_keyer_settings_changed)
        self._keyer_widget.apply_config(self._config.keyer)
        t_layout.addWidget(self._keyer_widget)
        self._macro_widget = MacroWidget()
        self._macro_widget.macro_triggered.connect(self._on_macro_triggered)
        self._macro_widget.stop_triggered.connect(self._on_macro_stop)
        self._macro_widget.apply_macros(self._config.cw_macros, self._config.callsign)
        t_layout.addWidget(self._macro_widget)
        self._cw_keyboard = CWKeyboard()
        self._cw_keyboard.char_sent.connect(self._on_cw_char)
        self._cw_keyboard.stop_requested.connect(self._on_macro_stop)
        t_layout.addWidget(self._cw_keyboard)
        v_layout.addWidget(self._cw_tray)
        self._on_cw_tray_toggled(True)

    def _set_contest_mode(self, on: bool) -> None:
        """Contest layout: CWT entry beside the spots, the plain log dock out of the way."""
        if self._contest_btn.isChecked() != on:
            self._contest_btn.setChecked(on)
        self._contest_panel.setVisible(on)
        self._log_dock.setVisible(not on and not self._short)
        self._mode_panel.setVisible(not on)       # CWT is CW; the height goes to the log instead
        self._apply_responsive()
        if on:
            total = max(self._main_split.width(), 1)
            self._main_split.setSizes([int(total * 0.55), int(total * 0.45)])
            self._contest_panel.focus_call()

    # Window sizes under which the layout gives up the extras, so that nothing is clipped.
    NARROW_W, SHORT_H = 1100, 800

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._apply_responsive()

    def _apply_responsive(self) -> None:
        w, h = self.width(), self.height()
        contest = self._contest_panel.isVisible()
        self._vfo_panel.set_compact(w < self.NARROW_W or h < (860 if contest else 760))
        self._meters_card.setVisible(w >= 1000)
        self._meters_card.setFixedWidth(340 if w >= 1300 else 250)
        short = h < self.SHORT_H
        if short != self._short:
            self._short = short
            self._cw_toggle.setChecked(not short)    # fold the CW tray away on short windows
            if not self._contest_panel.isVisible():
                self._log_dock.setVisible(not short)  # View > QSO Log brings it back

    def _on_cw_tray_toggled(self, shown: bool) -> None:
        self._cw_tray.setVisible(shown)
        self._cw_toggle.setText("▾ CW keyer && macros" if shown else "▸ CW keyer && macros")

    def _build_dock_panels(self) -> None:
        # QSO Log dock
        log_dock = QDockWidget("QSO Log", self)
        log_dock.setAllowedAreas(Qt.DockWidgetArea.BottomDockWidgetArea)
        self._log_dock = log_dock
        self._log_panel = LogPanel(self._adif_log or self._get_adif_log(), self._udp_logger)
        self._contest_panel.qso_logged.connect(self._log_panel.add_external)
        self._contest_panel.qso_removed.connect(self._log_panel.remove_last)
        self._log_panel.setMinimumHeight(110)     # explicit, so the dock never forces the window taller
        log_dock.setWidget(self._log_panel)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, log_dock)

        # The log is a short strip under the spot lists.
        self.resizeDocks([log_dock], [170], Qt.Orientation.Vertical)

    def _build_status_bar(self) -> None:
        sb: QStatusBar = self.statusBar()
        self._status_radio = QLabel("⚫ Disconnected")
        self._status_vcat = QLabel("vCAT: off")
        self._status_remote = QLabel("")       # shows share/client status
        self._status_cluster = QLabel("Cluster: off")
        self._status_pota = QLabel("POTA: off")
        self._status_rbn = QLabel("RBN: off")
        self._status_call = QLabel(f"📻 {self._config.callsign or '(no callsign)'}")
        sb.addWidget(self._status_radio)
        sb.addPermanentWidget(self._status_remote)
        sb.addPermanentWidget(self._status_vcat)
        sb.addPermanentWidget(self._status_cluster)
        sb.addPermanentWidget(self._status_pota)
        sb.addPermanentWidget(self._status_rbn)
        sb.addPermanentWidget(self._status_call)

    def _build_menu(self) -> None:
        mb = self.menuBar()

        # File
        file_menu = mb.addMenu("&File")
        settings_act = QAction("&Settings…", self)
        settings_act.setShortcut("Ctrl+,")
        settings_act.triggered.connect(self._on_settings)
        file_menu.addAction(settings_act)
        file_menu.addSeparator()
        quit_act = QAction("&Quit", self)
        quit_act.setShortcut("Ctrl+Q")
        quit_act.triggered.connect(QApplication.quit)
        file_menu.addAction(quit_act)

        # Radio
        radio_menu = mb.addMenu("&Radio")
        connect_act = QAction("&Connect / Disconnect", self)
        connect_act.triggered.connect(
            lambda: self._connect_btn.setChecked(not self._connect_btn.isChecked())
        )
        radio_menu.addAction(connect_act)
        radio_menu.addSeparator()
        for text, key, slot in (
            ("&Split on/off", "Ctrl+S", lambda: self._on_split_toggled(not self._split_on())),
            ("Copy VFO &A to B", "Ctrl+E", self._on_copy_a_to_b),
            ("S&wap VFO A and B", "Ctrl+J", self._on_swap_vfos),
            ("TX &up 1 kHz", "Ctrl+Up", lambda: self._nudge_tx(1000)),
            ("TX &down 1 kHz", "Ctrl+Down", lambda: self._nudge_tx(-1000)),
        ):
            act = QAction(text, self)
            act.setShortcut(QKeySequence(key))
            act.triggered.connect(lambda _=False, f=slot: f())
            radio_menu.addAction(act)

        # CW Macros — F1–F8 shortcuts
        macro_menu = mb.addMenu("&Macros")
        for i in range(8):
            act = QAction(f"&F{i + 1} Macro", self)
            act.setShortcut(QKeySequence(f"F{i + 1}"))
            act.triggered.connect(lambda _, idx=i: self._on_macro_triggered(idx))
            macro_menu.addAction(act)
        macro_menu.addSeparator()
        stop_act = QAction("&Stop CW", self)
        stop_act.setShortcut(QKeySequence("Escape"))
        stop_act.triggered.connect(self._on_macro_stop)
        macro_menu.addAction(stop_act)

        # View
        view_menu = mb.addMenu("&View")
        self._contest_act = QAction("&Contest mode (CWT)", self)
        self._contest_act.setCheckable(True)
        self._contest_act.setShortcut("Ctrl+K")
        self._contest_act.toggled.connect(self._set_contest_mode)
        view_menu.addAction(self._contest_act)
        view_menu.addAction(self._log_dock.toggleViewAction())

        # Help
        help_menu = mb.addMenu("&Help")
        about_act = QAction("&About 5trig", self)
        about_act.triggered.connect(self._on_about)
        help_menu.addAction(about_act)

    # ------------------------------------------------------------------
    # Signal connections
    # ------------------------------------------------------------------

    def _connect_signals(self) -> None:
        self._state_changed.connect(self._on_state_changed)
        self._spot_received.connect(self._cluster_panel.add_spot)
        self._pota_spot_received.connect(self._pota_panel.add_spot)
        self._rbn_spot_received.connect(self._rbn_panel.add_spot)
        self._connection_changed.connect(self._on_connection_changed)
        self._key_state.connect(self._on_key_state_ui)

    # ------------------------------------------------------------------
    # Radio connection
    # ------------------------------------------------------------------

    def _on_connect_toggle(self, checked: bool) -> None:
        if checked:
            asyncio.ensure_future(self._do_connect())
        else:
            asyncio.ensure_future(self._do_disconnect())

    async def _start_vcat(self) -> None:
        """Start the virtual CAT server (Kenwood + rigctld) on the current radio."""
        if not self._config.vcat.enabled or self._radio is None:
            return
        self._vcat = VCATServer(
            self._radio,
            host=self._config.vcat.host,
            port=self._config.vcat.port,
        )
        try:
            await self._vcat.start()
            self._status_vcat.setText(
                f"vCAT: {self._config.vcat.host}:{self._config.vcat.port}"
            )
        except OSError as e:
            logger.warning("vCAT server failed to start: %s", e)
            self._status_vcat.setText(f"vCAT: port {self._config.vcat.port} in use")
            self._vcat = None

    async def _do_connect(self) -> None:
        rm_cfg = self._config.remote

        # ---- Remote client mode ----
        if rm_cfg.client_enabled:
            host = rm_cfg.server_host
            port = rm_cfg.server_port
            if not host:
                self._show_error(
                    "Remote Connection",
                    "Remote mode is enabled but no server host is configured.\n"
                    "Go to Settings → Remote and enter the shack machine's IP address."
                )
                self._connect_btn.setChecked(False)
                return

            self._radio = RemoteRadio(host, port)
            self._radio.add_listener(self._on_radio_event)
            try:
                await self._radio.connect()
            except Exception as e:
                logger.error("Remote connect failed: %s", e)
                self._radio = None
                self._show_error(
                    "Remote Connection Error",
                    f"Could not connect to {host}:{port}:\n{e}\n\n"
                    "Check that 5trig is running on the shack machine with Share enabled."
                )
                self._connect_btn.setChecked(False)
                return

            self._status_remote.setText(f"🛰 Remote: {host}:{port}")
            # Virtual CAT on this machine, so WSJT-X and friends can control
            # the shack radio through the remote link.
            await self._start_vcat()
            # Start UDP audio client if the server advertised an audio port
            if self._radio.audio_udp_port is not None:
                self._audio_udp_client = AudioUDPClient(
                    server_host=host,
                    server_udp_port=self._radio.audio_udp_port,
                    sample_rate=self._config.waterfall.sample_rate,
                    output_target=self._config.remote.rx_audio_sink,
                    route=self._config.remote.rx_audio_route,
                )
                self._audio_udp_client.start()
                self._sync_audio_route_ui()
                if self._audio_udp_client.output_error:
                    msg = self._audio_udp_client.output_error
                    self._status_remote.setText(f"🛰 Remote: {host}:{port}  ⚠ no RX audio")
                    self.statusBar().showMessage(f"⚠ {msg}", 30000)

            self._start_tx_audio(host)

            if self._config.keyer.enabled:
                await self._start_keyer()
            self._start_sidetone()
            self._ensure_keyboard_cw_task()
            self._ptt_btn.setEnabled(True)
            self._ui_timer.start()
            self._connection_changed.emit(True)
            return

        # ---- Local radio mode ----
        model_name = self._config.radio.model
        port = self._config.radio.port
        cls = _RADIO_CLASSES.get(model_name, FT710)

        self._radio = cls()
        self._radio.add_listener(self._on_radio_event)

        try:
            await self._radio.connect(port)
        except Exception as e:
            logger.error("Failed to connect: %s", e)
            self._radio = None
            self._show_error(
                "Connection Error",
                f"Could not open {port}:\n{e}\n\n"
                "Check radio is on, USB cable connected, and port correct in Settings."
            )
            self._connect_btn.setChecked(False)
            return

        # Start virtual CAT
        await self._start_vcat()

        self._start_audio_scope()

        # Auto-start remote sharing if configured
        if rm_cfg.share_enabled:
            self._share_btn.setChecked(True)   # triggers _on_share_toggle

        # Open WinKeyer if a port is configured (independent of Share / keyer enabled)
        wk_port = self._config.keyer.winkeyer_port
        if wk_port and not self._winkeyer:
            try:
                self._winkeyer = WinKeyer(wk_port, speed=self._config.keyer.wpm, mode=self._config.keyer.mode)
                self._winkeyer.open()
            except Exception as e:
                logger.error("WinKeyer failed to open on %s: %s", wk_port, e)
                self._winkeyer = None

        # Start sidetone if enabled
        self._start_sidetone()

        # Start keyboard CW sidetone consumer
        self._ensure_keyboard_cw_task()

        # Start keyer if enabled
        if self._config.keyer.enabled:
            await self._start_keyer()

        # Auto-connect cluster
        if self._config.cluster.auto_connect and self._config.cluster.callsign:
            asyncio.ensure_future(self._start_cluster())

        self._share_btn.setEnabled(True)
        self._ptt_btn.setEnabled(True)
        self._ui_timer.start()
        self._connection_changed.emit(True)

    async def _do_disconnect(self) -> None:
        self._ui_timer.stop()

        # Stop keyer
        if self._keyer:
            await self._keyer.stop()
            self._keyer = None
            self._keyer_widget.set_key_active(False)

        if self._tx_audio_sender:
            self._tx_audio_sender.stop()
            self._tx_audio_sender = None

        # Stop remote audio client if running
        if self._audio_udp_client:
            self._audio_udp_client.stop()
            self._audio_udp_client = None
        self._audio_route.setEnabled(False)

        # Stop sidetone
        if self._sidetone:
            self._sidetone.stop()
            self._sidetone = None

        # Cancel keyboard CW sidetone consumer
        if self._keyboard_cw_task and not self._keyboard_cw_task.done():
            self._keyboard_cw_task.cancel()
            self._keyboard_cw_task = None
        while not self._keyboard_cw_queue.empty():
            self._keyboard_cw_queue.get_nowait()

        # Close WinKeyer (opened at connect, independent of Share)
        if self._winkeyer:
            self._winkeyer.close()
            self._winkeyer = None

        # Stop remote server if it was running
        if self._remote_server:
            await self._remote_server.stop()
            self._remote_server = None
            self._share_btn.setChecked(False)
            self._status_remote.setText("")

        if self._vcat:
            await self._vcat.stop()
            self._vcat = None
            self._status_vcat.setText("vCAT: off")

        if self._cluster:
            await self._cluster.stop()
            self._cluster = None

        if self._audio_scope:
            self._audio_scope.stop()
            self._audio_scope = None

        if self._radio:
            await self._radio.disconnect()
            self._radio = None

        self._share_btn.setEnabled(False)
        self._ptt_btn.setEnabled(False)
        self._ptt_btn.setChecked(False)
        self._status_remote.setText("")
        self._connection_changed.emit(False)

    # ------------------------------------------------------------------
    # Share toggle (shack side — starts / stops RemoteServer)
    # ------------------------------------------------------------------

    def _on_share_toggle(self, checked: bool) -> None:
        if checked:
            asyncio.ensure_future(self._start_remote_server())
        else:
            asyncio.ensure_future(self._stop_remote_server())

    async def _start_remote_server(self) -> None:
        if self._remote_server is not None:
            return      # already sharing (or starting): a second start would fail to bind
        rm_cfg = self._config.remote
        audio_port = rm_cfg.audio_udp_port if rm_cfg.audio_stream else None
        server = self._remote_server = RemoteServer(
            self._radio,
            host=rm_cfg.share_host,
            port=rm_cfg.server_port,
            audio_port=audio_port,
            audio_bitrate=rm_cfg.audio_bitrate,
            sample_rate=self._config.waterfall.sample_rate,
            winkeyer=self._winkeyer,
            paddle_udp_port=rm_cfg.paddle_udp_port,
            tx_audio_port=rm_cfg.tx_audio_udp_port if rm_cfg.tx_audio_sink else None,
            tx_audio_sink=rm_cfg.tx_audio_sink,
        )
        if self._audio_scope:
            # Forward raw PCM for Opus/UDP audio streaming
            if audio_port is not None:
                self._audio_scope.add_pcm_callback(self._remote_server.on_pcm)
        try:
            await server.start()
            if self._remote_server is not server:
                return      # disconnected while starting; _do_disconnect stopped it
            import socket
            local_ip = socket.gethostbyname(socket.gethostname())
            audio_info = f" + audio UDP:{audio_port}" if audio_port else ""
            self._status_remote.setText(
                f"📡 Sharing: {local_ip}:{rm_cfg.server_port}{audio_info}"
            )
            logger.info("Remote server started on port %d", rm_cfg.server_port)
            if rm_cfg.tx_audio_sink:
                err = server.tx_audio_error
                if err:
                    self._status_remote.setText(self._status_remote.text() + "  ⚠ no TX audio")
                    self.statusBar().showMessage(f"⚠ {err}", 30000)
                else:
                    self._status_remote.setText(
                        self._status_remote.text() + f" + TX audio UDP:{rm_cfg.tx_audio_udp_port}"
                    )
        except OSError as e:
            logger.error("Remote server failed to start: %s", e)
            self._status_remote.setText(f"📡 Share failed: port {rm_cfg.server_port} in use")
            # Undo only what this attempt did; never clear a different, live server.
            if self._audio_scope:
                self._audio_scope.remove_pcm_callback(server.on_pcm)
            try:
                await server.stop()
            except Exception:
                logger.debug("cleanup of failed remote server start", exc_info=True)
            if self._remote_server is server:
                self._remote_server = None
            self._share_btn.setChecked(False)

    async def _stop_remote_server(self) -> None:
        if self._remote_server:
            if self._audio_scope:
                self._audio_scope.remove_pcm_callback(self._remote_server.on_pcm)
            await self._remote_server.stop()
            self._remote_server = None
        self._status_remote.setText("")

    # ------------------------------------------------------------------
    # Audio scope
    # ------------------------------------------------------------------

    def _start_audio_scope(self) -> None:
        wf_cfg = self._config.waterfall
        self._audio_scope = AudioScopeSource(
            device=wf_cfg.audio_device,
            pw_node=wf_cfg.pw_node,
            sample_rate=wf_cfg.sample_rate,
            fft_size=wf_cfg.fft_size,
            display_bandwidth_hz=wf_cfg.audio_bandwidth_hz,
        )
        # Run in thread to avoid blocking Qt event loop
        import threading
        t = threading.Thread(target=self._audio_scope.start, daemon=True)
        t.start()

    def _start_tx_audio(self, host: str) -> None:
        """Client mode: send WSJT-X's audio to the shack while PTT is requested."""
        rm_cfg = self._config.remote
        if not rm_cfg.tx_capture_sink:
            return
        radio = self._radio
        if radio is None or radio.tx_audio_udp_port is None:
            msg = ("TX audio not available: the shack is not offering it "
                   "(set its TX audio sink in Settings > Remote and restart Share)")
            logger.warning(msg)
            self.statusBar().showMessage(f"⚠ {msg}", 30000)
            return
        self._tx_audio_sender = TxAudioSender(
            server_host=host,
            server_udp_port=radio.tx_audio_udp_port,
            capture_sink=rm_cfg.tx_capture_sink,
            gate=TxGate(lambda: radio.ptt_requested or radio.state.ptt),
            sample_rate=self._config.waterfall.sample_rate,
        )
        self._tx_audio_sender.start()
        if self._tx_audio_sender.error:
            self.statusBar().showMessage(f"⚠ {self._tx_audio_sender.error}", 30000)
            self._tx_audio_sender = None

    # ------------------------------------------------------------------
    # CW Keyer
    # ------------------------------------------------------------------

    async def _start_keyer(self) -> None:
        """Create and start the CW keyer using current config + widget state."""
        # Sync config from widget before starting
        self._sync_keyer_config()
        self._keyer = CWKeyer(
            radio=self._radio,
            config=self._config.keyer,
            key_state_callback=self._on_key_state,
        )
        await self._keyer.start()

    def _sync_keyer_config(self) -> None:
        """Copy widget state → config (before starting keyer)."""
        cfg = self._config.keyer
        cfg.mode = self._keyer_widget.mode
        cfg.wpm = self._keyer_widget.wpm

    def _on_key_state(self, down: bool) -> None:
        """Called from asyncio loop when the key goes down/up.

        Updates the LED in the keyer widget and gates the sidetone.
        """
        self._keyer_widget.set_key_active(down)
        if self._sidetone and not (self._winkeyer and self._winkeyer.is_open):
            self._sidetone.key(down)

    def _on_key_state_ui(self, down: bool) -> None:
        """Slot for _key_state signal — runs on main thread from WinKeyer thread."""
        self._keyer_widget.set_key_active(down)

    def _on_keyer_settings_changed(self) -> None:
        """User changed mode or WPM in the keyer widget."""
        wpm = self._keyer_widget.wpm
        if self._winkeyer:
            self._winkeyer.set_speed(wpm)
        if self._keyer is None:
            return
        self._keyer.update_wpm(wpm)
        self._keyer.update_mode(self._keyer_widget.mode)

    # ------------------------------------------------------------------
    # Cluster
    # ------------------------------------------------------------------

    async def _start_cluster(self) -> None:
        cfg = self._config.cluster
        self._cluster = ClusterClient(cfg.host, cfg.port, cfg.callsign)
        self._cluster.add_spot_callback(
            lambda spot: self._spot_received.emit(spot)
        )
        await self._cluster.start()
        self._status_cluster.setText(f"Cluster: {cfg.host}")

    # ------------------------------------------------------------------
    # POTA
    # ------------------------------------------------------------------

    async def _start_pota(self) -> None:
        cfg = self._config.pota
        self._pota = PotaClient(poll_interval=cfg.poll_interval)
        self._pota.add_spot_callback(
            lambda spot: self._pota_spot_received.emit(spot)
        )
        await self._pota.start()
        self._status_pota.setText("POTA: on")

    def _pota_settings(self) -> tuple:
        p = self._config.pota
        return (p.enabled, p.poll_interval)

    async def _restart_pota(self) -> None:
        await self._stop_pota()
        if self._config.pota.enabled:
            await self._start_pota()

    async def _stop_pota(self) -> None:
        if self._pota:
            await self._pota.stop()
            self._pota = None
            self._status_pota.setText("POTA: off")

    # ------------------------------------------------------------------
    # RBN
    # ------------------------------------------------------------------

    async def _start_rbn(self) -> None:
        cfg = self._config.rbn
        call = cfg.callsign or self._config.callsign
        if not call:
            self._status_rbn.setText("RBN: no callsign")
            return
        self._rbn = RbnClient(cfg.host, cfg.port, call)
        self._rbn.add_spot_callback(lambda spot: self._rbn_spot_received.emit(spot))
        await self._rbn.start()
        self._status_rbn.setText("RBN: on")

    def _rbn_settings(self) -> tuple:
        r = self._config.rbn
        return (r.enabled, r.host, r.port, r.callsign or self._config.callsign)

    async def _restart_rbn(self) -> None:
        await self._stop_rbn()
        if self._config.rbn.enabled:
            await self._start_rbn()

    async def _stop_rbn(self) -> None:
        if self._rbn:
            await self._rbn.stop()
            self._rbn = None
        self._status_rbn.setText("RBN: off")

    # ------------------------------------------------------------------
    # Radio event listener (asyncio coroutine)
    # ------------------------------------------------------------------

    async def _on_radio_event(self, event: RadioEvent, payload) -> None:
        if event == RadioEvent.STATE_CHANGED:
            self._state_changed.emit(payload)
            # Forward state to any connected remote clients
            if self._remote_server:
                await self._remote_server.on_state_changed(payload)
        elif isinstance(self._radio, RemoteRadio):
            # Client mode: the link to the shack can drop (WiFi switch, sleep) and
            # RemoteRadio reopens it by itself.  Say so, so a dead link is never silent.
            where = f"{self._config.remote.server_host}:{self._config.remote.server_port}"
            if event == RadioEvent.DISCONNECTED and self._radio.reconnecting:
                self._status_remote.setText(f"🛰 Remote: {where}  ⚠ link lost, reconnecting…")
            elif event == RadioEvent.CONNECTED:
                self._status_remote.setText(f"🛰 Remote: {where}")

    # ------------------------------------------------------------------
    # Qt Slots
    # ------------------------------------------------------------------

    @Slot(object)
    def _on_state_changed(self, state: RadioState) -> None:
        self._vfo_panel.update_state(state)
        self._mode_panel.set_mode(state.mode)
        self._filter_panel.update_state(state)
        smeter = state.meter_values.get(Meters.SMETER, 0.0)
        self._smeter.set_value(smeter)
        self._tx_meters.update_state(state)
        self._power_ctl.set_max(getattr(self._radio, "POWER_MAX_W", 100))
        self._power_ctl.update_state(state)
        self._log_panel.update_radio_state(state)
        self._contest_panel.update_radio_state(state)

    @Slot(bool)
    def _on_connection_changed(self, connected: bool) -> None:
        if connected:
            if isinstance(self._radio, RemoteRadio):
                model = self._radio.state.model
                host = self._config.remote.server_host
                self._status_radio.setText(f"🟢 {model} @ {host}")
                if not self._radio.supports("split") or not self._radio.supports("power"):
                    # Stays up: an old shack ignores these commands without any error.
                    self._status_radio.setText(
                        self._status_radio.text()
                        + "  ⚠ shack's 5trig is out of date: split, A=B/swap and power won't work until it is updated"
                    )
                    self._power_ctl.setToolTip("Needs the shack's 5trig to be updated")
            else:
                model = self._config.radio.model
                port = self._config.radio.port
                self._status_radio.setText(f"🟢 {model} @ {port}")
            self._connect_btn.setText("⚡ Disconnect")
        else:
            self._status_radio.setText("⚫ Disconnected")
            self._connect_btn.setText("⚡ Connect")

    def _on_ui_timer(self) -> None:
        """Periodic UI refresh — request fresh state from radio."""
        if self._radio and self._radio.state.connected:
            self._radio.get_freq(VFO.A)
            self._radio.get_freq(VFO.B)

    # ------------------------------------------------------------------
    # CW Macros
    # ------------------------------------------------------------------

    def _on_macro_triggered(self, idx: int) -> None:
        """Send CW macro slot *idx* via WinKeyer (local or remote)."""
        macros = self._config.cw_macros
        if idx >= len(macros):
            return
        text = macros[idx].text.strip()
        if not text:
            return
        text = text.replace("{CALL}", self._config.callsign or "")

        if isinstance(self._radio, RemoteRadio):
            if not self._radio.cw_send_text(text):
                # Link is down or reconnecting: nothing went out.  Say so, and don't
                # light the Stop button or play sidetone for a macro that never sent.
                self.statusBar().showMessage(
                    "⚠ MACRO NOT SENT - link to the shack is down. Resend once reconnected.",
                    15000,
                )
                return
            self._macro_widget.set_active(True)
            # Simulate local dit/dah events for sidetone + LED
            # since the server's WinKeyer breakin bit doesn't fire
            # reliably during text playback.
            if self._config.keyer.sidetone or self._config.keyer.enabled:
                events = _generate_cw_events(text, self._config.keyer.wpm)
                self._macro_task = asyncio.ensure_future(
                    self._schedule_cw_events(events)
                )
        elif self._winkeyer and self._winkeyer.is_open:
            self._winkeyer.clear_buffer()
            self._winkeyer.send_text(text)
            self._macro_widget.set_active(True)

    def _on_macro_stop(self) -> None:
        """Abort current WinKeyer transmission."""
        if self._macro_task and not self._macro_task.done():
            self._macro_task.cancel()
            self._macro_task = None
        if self._keyboard_cw_task and not self._keyboard_cw_task.done():
            self._keyboard_cw_task.cancel()
        self._keyboard_cw_task = None
        if isinstance(self._radio, RemoteRadio):
            self._radio.cw_stop()
        elif self._winkeyer and self._winkeyer.is_open:
            self._winkeyer.clear_buffer()
        self._macro_widget.set_active(False)
        if self._sidetone:
            self._sidetone.key(False)
        self._key_state.emit(False)
        # Clear queued keyboard chars so they don't play after stop
        while not self._keyboard_cw_queue.empty():
            self._keyboard_cw_queue.get_nowait()
        self._keyboard_sideline_active = False
        if self._radio:
            self._ensure_keyboard_cw_task()      # Stop must not end the sidetone for later typing

    def _on_cw_char(self, ch: str) -> None:
        """Send a single character to the WinKeyer (local or remote)."""
        if isinstance(self._radio, RemoteRadio):
            if not self._radio.cw_send_char(ch):
                self.statusBar().showMessage(
                    "⚠ CW character NOT sent - link to the shack is down.", 15000
                )
                return
        elif self._winkeyer and self._winkeyer.is_open:
            self._winkeyer.send_text(ch)

        if self._config.keyer.sidetone or self._config.keyer.enabled:
            self._keyboard_sideline_active = True
            self._keyboard_cw_queue.put_nowait(ch.upper())

    # ------------------------------------------------------------------
    # Sidetone
    # ------------------------------------------------------------------

    def _start_sidetone(self) -> None:
        """Start the software sidetone if enabled in config.

        WinKeyer key / busy callbacks are always registered so the
        TX indicator LED (and sidetone when enabled) work during
        macro playback, regardless of the sidetone config setting.
        """
        logger.info("_start_sidetone called (remote=%s)", isinstance(self._radio, RemoteRadio))
        if self._config.keyer.sidetone:
            self._sidetone = SidetoneGenerator(
                freq=self._config.keyer.sidetone_freq,
                volume=self._config.keyer.sidetone_volume,
            )
            self._sidetone.start()
        if self._winkeyer and self._winkeyer.is_open:
            self._winkeyer.set_key_callback(self._on_wk_key_event)
            self._winkeyer.set_busy_callback(self._on_wk_busy_event)
        elif isinstance(self._radio, RemoteRadio):
            self._radio.set_key_callback(self._on_wk_key_event)

    def _on_wk_key_event(self, down: bool) -> None:
        """Called from WinKeyer status thread on breakin change (key down/up)."""
        logger.info("WK key event: down=%s, sidetone=%s", down, self._sidetone is not None)
        if self._sidetone and not self._keyboard_sideline_active:
            self._sidetone.key(down)
        self._key_state.emit(down)

    def _on_wk_busy_event(self, busy: bool) -> None:
        """Called from WinKeyer status thread on buffer busy/idle."""
        logger.info("WK busy event: busy=%s, sidetone=%s", busy, self._sidetone is not None)
        if self._sidetone and not self._keyboard_sideline_active:
            self._sidetone.key(busy)
        self._key_state.emit(busy)

    async def _schedule_cw_events(self, events: list[tuple[bool, float]]) -> None:
        """Play key events with timing. Cancelled on macro stop."""
        for down, duration_ms in events:
            self._sim_key(down)
            await asyncio.sleep(duration_ms / 1000.0)

    def _sim_key(self, down: bool) -> None:
        """Drive sidetone and TX LED from the locally simulated element timing."""
        if self._sidetone:
            self._sidetone.key(down)
        self._key_state.emit(down)

    def _ensure_keyboard_cw_task(self) -> None:
        """Run the keyboard-CW sidetone player (local and remote; restart after a Stop)."""
        if self._keyboard_cw_task is None or self._keyboard_cw_task.done():
            self._keyboard_cw_task = asyncio.ensure_future(self._consume_keyboard_cw())

    async def _consume_keyboard_cw(self) -> None:
        """Play sidetone for keyboard CW characters sequentially."""
        unit = 1200.0 / self._config.keyer.wpm
        while True:
            ch = await self._keyboard_cw_queue.get()
            if ch not in _CW_ELEMENTS:
                self._keyboard_sideline_active = not self._keyboard_cw_queue.empty()
                continue
            try:
                events = _generate_cw_events(ch, self._config.keyer.wpm)
                await self._schedule_cw_events(events)
                # Inter-character gap: _generate_cw_events for a single char
                # leaves only 1 unit (element space). Add 2 more for 3-unit spacing.
                await asyncio.sleep(2 * unit / 1000.0)
            finally:
                # Stay "active" while more characters are queued, so a late busy/key
                # event from the shack can't key the sidetone in the gaps between them.
                self._keyboard_sideline_active = not self._keyboard_cw_queue.empty()

    # ------------------------------------------------------------------
    # VFO / Mode / PTT
    # ------------------------------------------------------------------

    def _on_freq_entered(self, vfo: VFO, hz: int) -> None:
        if self._radio:
            self._radio.set_freq(hz, vfo)

    def _on_mode_selected(self, mode: Mode) -> None:
        if self._radio:
            self._radio.set_mode(mode)

    def _sync_audio_route_ui(self) -> None:
        """Show the client's current route; the choice only matters with a sink configured."""
        client = self._audio_udp_client
        has_sink = bool(self._config.remote.rx_audio_sink)
        self._audio_route.setEnabled(client is not None and has_sink)
        if not has_sink:
            self._audio_route.setToolTip(
                "Audio plays on the speakers.  Set an RX sink in Settings > Remote "
                "to route it into WSJT-X instead.")
        if client is not None:
            i = self._audio_route.findData(client.route)
            self._audio_route.blockSignals(True)
            self._audio_route.setCurrentIndex(max(i, 0))
            self._audio_route.blockSignals(False)

    def _on_audio_route(self, _row: int) -> None:
        client = self._audio_udp_client
        if client is None:
            return
        route = self._audio_route.currentData()
        client.set_route(route)
        self._config.remote.rx_audio_route = route
        save_config(self._config)
        if client.output_error:
            self.statusBar().showMessage(f"⚠ {client.output_error}", 30000)
        else:
            self.statusBar().showMessage(f"RX audio: {self._audio_route.currentText()}", 5000)

    def _on_filter_width(self, idx: int) -> None:
        if self._radio:
            self._radio.set_filter_width(idx)

    def _on_filter_narrow(self, on: bool) -> None:
        if self._radio:
            self._radio.set_narrow(on)

    def _on_filter_shift(self, hz: int) -> None:
        if self._radio:
            self._radio.set_if_shift(hz)

    def _on_ptt_toggle(self, checked: bool) -> None:
        if self._radio:
            self._radio.set_ptt(checked)

    # --- Split / VFO transfer -------------------------------------------------

    def _split_on(self) -> bool:
        return bool(self._radio and self._radio.state.split)

    def _shack_supports(self, cap: str, what: str) -> bool:
        """False (with a message) if we are a remote client and the shack's 5trig is too old
        to act on *what*.  Such a server drops the command without any error, so without this
        the button would flick on and straight back off."""
        radio = self._radio
        if isinstance(radio, RemoteRadio) and not radio.supports(cap):
            self.statusBar().showMessage(
                f"⚠ The shack's 5trig is too old for {what}. Update it there (same version as this one).",
                15000,
            )
            self._vfo_panel.update_state(radio.state)
            return False
        return True

    def _request_split(self, on: bool) -> None:
        """Ask for split and check that the radio really followed; the button shows the
        radio's state, never our request."""
        self._radio.set_split(on)
        QTimer.singleShot(2500, lambda: self._verify_split(on))

    def _verify_split(self, wanted: bool) -> None:
        if self._radio and self._radio.state.split != wanted:
            self.statusBar().showMessage(
                f"⚠ Split did not turn {'on' if wanted else 'off'}: the radio did not confirm it", 15000
            )
            self._vfo_panel.update_state(self._radio.state)

    def _on_split_toggled(self, on: bool) -> None:
        """Split on: transmit on VFO-B, receive on VFO-A.  Off: simplex."""
        if not self._radio or not self._shack_supports("split", "split"):
            return
        st = self._radio.state
        if on and b_needs_sync(st.vfo_a_hz, st.vfo_b_hz):
            # B was left on another band; don't transmit there.
            self._radio.set_freq(st.vfo_a_hz, VFO.B)
        self._request_split(on)

    def _on_copy_a_to_b(self) -> None:
        if self._radio and self._shack_supports("split", "A=B"):
            self._radio.copy_a_to_b()

    def _on_swap_vfos(self) -> None:
        if self._radio and self._shack_supports("split", "A⇄B"):
            self._radio.swap_vfos()

    def _on_power_requested(self, watts: int) -> None:
        if self._radio and self._shack_supports("power", "power control"):
            self._radio.set_power(watts)

    def _on_tx_freq_requested(self, hz: float) -> None:
        """Set the transmit frequency (VFO-B) and make sure split is on."""
        if not self._radio or not self._shack_supports("split", "split"):
            return
        self._radio.set_freq(int(hz), VFO.B)
        if not self._radio.state.split:
            self._request_split(True)

    def _on_dial_tuned(self, vfo: VFO, delta_hz: int) -> None:
        if not self._radio:
            return
        st = self._radio.state
        last_hz, last_at = self._dial_last.get(vfo, (0, 0.0))
        if time.monotonic() - last_at < 0.6 and last_hz > 0:
            base = last_hz               # radio hasn't reported our last step yet
        else:
            base = st.vfo_a_hz if vfo == VFO.A else st.vfo_b_hz
        if base <= 0:
            return
        target = max(100_000, min(75_000_000, base + delta_hz))
        self._dial_last[vfo] = (target, time.monotonic())
        self._dial_target[vfo] = target
        self._vfo_panel.show_pending(vfo, target)
        if not self._dial_timer.isActive():
            self._dial_timer.start()

    def _flush_dial(self) -> None:
        targets, self._dial_target = self._dial_target, {}
        if not self._radio:
            return
        for vfo, hz in targets.items():
            self._radio.set_freq(hz, vfo)

    def _nudge_tx(self, delta_hz: int) -> None:
        if self._radio and self._radio.state.split:
            self._on_tx_freq_requested(self._radio.state.vfo_b_hz + delta_hz)

    def _tune_to(self, hz: float) -> None:
        """Jump VFO-A to a band or spot.  With split on, TX follows so we never
        transmit on the previous station's frequency (re-apply an offset afterwards)."""
        if not self._radio:
            return
        self._radio.set_freq(int(hz), VFO.A)
        if self._radio.state.split:
            self._radio.set_freq(int(hz), VFO.B)

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------

    def _on_settings(self) -> None:
        # The dialog edits the config in place, so snapshot what the feeds depend on first.
        old_rbn = self._rbn_settings()
        old_pota = self._pota_settings()
        dlg = SettingsDialog(self._config, self)
        if dlg.exec():
            self._config = dlg.updated_config()
            if self._rbn_settings() != old_rbn:
                asyncio.ensure_future(self._restart_rbn())
            if self._pota_settings() != old_pota:
                asyncio.ensure_future(self._restart_pota())
            save_config(self._config)
            self._contest_panel.set_callsign(self._config.callsign)
            self._status_call.setText(
                f"📻 {self._config.callsign or '(no callsign)'}"
            )
            self._macro_widget.apply_macros(
                self._config.cw_macros, self._config.callsign
            )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _get_adif_log(self) -> ADIFLog:
        if self._adif_log is None:
            log_dir = Path(self._config.logging.log_dir)
            log_dir.mkdir(parents=True, exist_ok=True)
            self._adif_log = ADIFLog(log_dir / self._config.logging.adif_file)
        return self._adif_log

    def _setup_logging_backend(self) -> None:
        self._adif_log = self._get_adif_log()
        if self._config.logging.udp_enabled:
            self._udp_logger.add_destination(
                UDPDestination(
                    host=self._config.logging.udp_host,
                    port=self._config.logging.udp_port,
                )
            )

    def _apply_dark_theme(self) -> None:
        QApplication.instance().setStyleSheet(theme.STYLESHEET)  # type: ignore[union-attr]

    def _on_about(self) -> None:
        QMessageBox.about(
            self,
            "About 5trig",
            "<h2>5trig</h2>"
            "<p>Cross-platform Yaesu transceiver control</p>"
            "<p>Supports: FT-710 · FTdx-10 · FTdx-101</p>"
            "<p>Python + PySide6</p>",
        )

    def closeEvent(self, event) -> None:
        # Stop the audio scope now rather than in _do_disconnect: that runs after the
        # window is gone, and pw-record would keep emitting into a destroyed signal.
        if self._audio_scope:
            self._audio_scope.stop()
            self._audio_scope = None
        asyncio.ensure_future(self._do_disconnect())
        asyncio.ensure_future(self._stop_pota())
        asyncio.ensure_future(self._stop_rbn())
        if self._control:
            asyncio.ensure_future(self._control.stop())
        save_config(self._config)
        self._udp_logger.close()
        event.accept()
