"""Shared colours and the application stylesheet.

One place for the palette so the VFO cards, meters and buttons agree.  Widgets
that paint themselves import the constants; everything else is styled by
``STYLESHEET`` through object names and the ``chip`` / ``accent`` properties.
"""

from __future__ import annotations

BG = "#0B0F14"          # window / waterfall background
PANEL = "#141A21"       # cards
PANEL_HI = "#1B232C"    # raised: buttons, inputs
BORDER = "#2A343F"
TEXT = "#D5DDE5"
MUTED = "#7D8B99"
ACCENT = "#39C5FF"      # frequency digits, selected controls
RX = "#3DDC84"          # receive
TX = "#FF5A4F"          # transmit
WARN = "#E3B341"

STYLESHEET = f"""
QMainWindow, QWidget {{ background-color: {BG}; color: {TEXT}; }}
QMenuBar {{ background-color: {PANEL}; }}
QMenuBar::item:selected {{ background-color: {PANEL_HI}; }}
QMenu {{ background-color: {PANEL}; border: 1px solid {BORDER}; }}
QMenu::item:selected {{ background-color: {PANEL_HI}; }}
QToolBar {{ background-color: {PANEL}; border-bottom: 1px solid {BORDER}; spacing: 6px; padding: 3px; }}
QDockWidget {{ background-color: {PANEL}; }}
QDockWidget::title {{ background-color: {PANEL_HI}; padding: 4px; }}
QStatusBar {{ background-color: {PANEL}; }}
QToolTip {{ background-color: {PANEL_HI}; color: {TEXT}; border: 1px solid {BORDER}; }}
QLineEdit, QComboBox, QSpinBox {{
    background-color: {PANEL_HI}; border: 1px solid {BORDER};
    border-radius: 4px; padding: 3px 6px; color: {TEXT};
}}
QGroupBox {{ border: 1px solid {BORDER}; margin-top: 8px; }}
QGroupBox::title {{ subcontrol-origin: margin; padding: 0 4px; }}
QTableWidget {{ background-color: {BG}; gridline-color: {PANEL_HI}; }}
QTableWidget::item:selected {{ background-color: #0D419D; }}
QHeaderView::section {{ background-color: {PANEL_HI}; border: 1px solid {BORDER}; padding: 3px; }}
QTabWidget::pane {{ border: 1px solid {BORDER}; border-radius: 6px; top: -1px; }}
QTabBar::tab {{
    background: {PANEL}; color: {MUTED}; border: 1px solid {BORDER};
    padding: 6px 16px; margin-right: 2px; border-top-left-radius: 6px; border-top-right-radius: 6px;
}}
QTabBar::tab:selected {{ background: {PANEL_HI}; color: {TEXT}; border-bottom-color: {PANEL_HI}; }}
QLabel {{ background: transparent; }}
QSplitter::handle {{ background-color: {BORDER}; }}

QPushButton {{
    background-color: {PANEL_HI}; border: 1px solid {BORDER};
    border-radius: 5px; padding: 5px 12px; color: {TEXT};
}}
QPushButton:hover {{ background-color: #26313D; }}
QPushButton:pressed {{ background-color: {PANEL}; }}
QPushButton:disabled {{ color: #4A5663; }}
QPushButton:checked {{ background-color: #0B5A7A; border-color: {ACCENT}; color: white; }}

/* small square-ish buttons: bands, offsets, A=B */
QPushButton[chip="true"] {{ padding: 3px 7px; font-size: 11px; min-width: 30px; }}

/* split toggle: the control the operator reaches for most in a pileup */
QPushButton#splitBtn {{
    font-size: 15px; font-weight: bold; letter-spacing: 2px;
    padding: 9px 18px; min-width: 96px; border-radius: 7px;
}}
QPushButton#splitBtn:checked {{ background-color: {TX}; border-color: #FF8A80; color: white; }}

QPushButton#pttBtn:checked {{ background-color: #CC1F1A; border-color: {TX}; color: white; font-weight: bold; }}
QPushButton#connectBtn:checked {{ background-color: #1F7A3E; border-color: {RX}; color: white; font-weight: bold; }}
QPushButton#shareBtn:checked {{ background-color: #0B5A7A; border-color: {ACCENT}; color: white; font-weight: bold; }}

QToolButton#trayToggle {{
    background-color: {PANEL}; border: 1px solid {BORDER}; border-radius: 5px;
    padding: 3px 10px; color: {MUTED};
}}
QToolButton#trayToggle:checked {{ color: {TEXT}; }}

QFrame#card {{ background-color: {PANEL}; border: 1px solid {BORDER}; border-radius: 8px; }}
QLabel[muted="true"] {{ color: {MUTED}; font-size: 11px; }}
QLabel#offsetReadout {{ color: {TEXT}; font-family: monospace; font-size: 13px; }}
"""
