"""
Calm cosmic theme for Rush Royale AI Assistant.

The theme intentionally keeps the existing dense desktop layout while unifying
color, typography, focus, and component states across the application.
"""

import bisect
import colorsys
import re
from pathlib import Path

from PyQt6.QtCore import QEvent, QObject
from PyQt6.QtWidgets import QDialog

DARK_STYLESHEET = """
QMainWindow, QDialog {
    background-color: #0D0D0D;
}

QWidget {
    color: #D8D8D8;
    font-family: "Segoe UI";
    font-size: 12px;
}

QWidget:disabled {
    color: #66707E;
}

/* Surfaces */
QFrame.sidebar-panel {
    background-color: #12161D;
    border: 1px solid #29445D;
    border-radius: 7px;
    padding: 6px;
}

QFrame.card {
    background-color: #12161D;
    border: 1px solid #29445D;
    border-radius: 7px;
    padding: 7px 9px;
}

QFrame.card-highlight {
    background-color: #191D25;
    border: 1px solid #3B424E;
    border-radius: 7px;
    padding: 9px;
}

QFrame.banner-warning {
    background-color: #191D25;
    border: 1px solid #D26F6F;
    border-radius: 5px;
    padding: 5px 9px;
}

QGroupBox {
    background-color: #12161D;
    border: 1px solid #29445D;
    border-radius: 7px;
    margin-top: 12px;
    padding-top: 11px;
    font-size: 11px;
    font-weight: 700;
    color: #F1F3F5;
}

QGroupBox::title {
    subcontrol-origin: margin;
    left: 9px;
    padding: 0 5px;
    color: #F1F3F5;
}

QLabel {
    color: #D8D8D8;
    background: transparent;
}

QLabel.metric-value {
    font-size: 16px;
    font-weight: 700;
    color: #F1F3F5;
}

QLabel.metric-label {
    font-size: 10px;
    font-weight: 700;
    color: #8F98A6;
}

QLabel.metric-unknown {
    font-size: 11px;
    font-weight: 600;
    color: #8F98A6;
    background-color: #191D25;
    border: 1px solid #303642;
    border-radius: 3px;
    padding: 2px 5px;
}

/* Status and confidence badges */
QLabel.state-pill-active {
    font-size: 10px;
    font-weight: 700;
    color: #A7D4B0;
    background-color: rgba(121, 184, 135, 24);
    border: 1px solid #668F70;
    border-radius: 3px;
    padding: 2px 5px;
}

QLabel.state-pill-inactive {
    font-size: 10px;
    font-weight: 600;
    color: #8F98A6;
    background-color: #191D25;
    border: 1px solid #303642;
    border-radius: 3px;
    padding: 2px 5px;
}

QLabel.conf-insufficient {
    font-size: 10px;
    font-weight: 700;
    color: #E7A1A1;
    background-color: rgba(210, 111, 111, 25);
    border: 1px solid #A65B5B;
    border-radius: 3px;
    padding: 3px 7px;
}

QLabel.conf-learning {
    font-size: 10px;
    font-weight: 700;
    color: #E4C47D;
    background-color: rgba(210, 169, 92, 24);
    border: 1px solid #A98549;
    border-radius: 3px;
    padding: 3px 7px;
}

QLabel.conf-ready {
    font-size: 10px;
    font-weight: 700;
    color: #A7D4B0;
    background-color: rgba(121, 184, 135, 24);
    border: 1px solid #668F70;
    border-radius: 3px;
    padding: 3px 7px;
}

/* Buttons */
QPushButton {
    min-height: 18px;
    background-color: #202020;
    color: #F1F1F1;
    border: 1px solid #4A4A4A;
    border-radius: 5px;
    padding: 6px 11px;
    font-weight: 600;
    font-size: 11px;
}

QPushButton:hover {
    background-color: #2D2D2D;
    border-color: #8A8A8A;
    color: #F1F3F5;
}

QPushButton:focus {
    border: 1px solid #BDA66B;
    color: #F1F3F5;
}

QPushButton:pressed {
    background-color: #101319;
    border-color: #BDA66B;
}

QPushButton:checked {
    background-color: #3A3A3A;
    border: 1px solid #F1F1F1;
    color: #FFFFFF;
}

QPushButton:disabled {
    background-color: #12151B;
    color: #66707E;
    border-color: #252A33;
}

QPushButton#btn_start {
    background-color: #235C32;
    border: 2px solid #75E091;
    color: #FFFFFF;
    font-weight: 700;
}

QPushButton#btn_start:hover, QPushButton#btn_start:focus {
    background-color: #2F7541;
    border-color: #A2F4B6;
}

QPushButton#btn_pause {
    background-color: #665016;
    border: 2px solid #F2C94C;
    color: #FFFFFF;
    font-weight: 700;
}

QPushButton#btn_pause:hover, QPushButton#btn_pause:focus {
    background-color: #80661D;
    border-color: #FFE083;
}

QPushButton#btn_stop {
    background-color: #672B30;
    border: 2px solid #F07A82;
    color: #FFFFFF;
    font-weight: 700;
}

QPushButton#btn_stop:hover, QPushButton#btn_stop:focus {
    background-color: #82383F;
    border-color: #FFA0A6;
}

QPushButton#btn_pause:disabled, QPushButton#btn_stop:disabled {
    background-color: #17191D;
    border: 1px solid #343943;
    color: #69717D;
}

/* Secondary controls use distinct neutral shades so each action is easy to
   find while keeping the monochrome palette. */
QPushButton#btn_calibration { background-color: #234B68; border: 2px solid #72B9E8; color: #FFFFFF; }
QPushButton#btn_dataset { background-color: #553A73; border: 2px solid #B38AE1; color: #FFFFFF; }
QPushButton#btn_raw { background-color: #202020; border-color: #6F6F6F; color: #D8D8D8; }
QPushButton#btn_replay { background-color: #292929; border-color: #8A8A8A; color: #EEEEEE; }
QPushButton#btn_scan { background-color: #383838; border-color: #B0B0B0; color: #FFFFFF; }
QPushButton#btn_dbg_off { background-color: #1D1D1D; border-color: #666666; }
QPushButton#btn_dbg_compact { background-color: #2A2A2A; border-color: #969696; }
QPushButton#btn_dbg_full { background-color: #373737; border-color: #C0C0C0; }
QPushButton#btn_calibration:hover, QPushButton#btn_dataset:hover,
QPushButton#btn_raw:hover, QPushButton#btn_replay:hover,
QPushButton#btn_scan:hover, QPushButton#btn_dbg_off:hover,
QPushButton#btn_dbg_compact:hover, QPushButton#btn_dbg_full:hover {
    background-color: #464646;
    border-color: #F0F0F0;
}

/* Inputs */
QCheckBox {
    color: #B8BEC8;
    font-weight: 600;
    font-size: 11px;
    spacing: 6px;
}

QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border: 1px solid #3B424E;
    border-radius: 3px;
    background-color: #12151B;
}

QCheckBox::indicator:hover, QCheckBox::indicator:focus {
    border-color: #C080FF;
}

QCheckBox::indicator:checked {
    background-color: #A965FF;
    border: 1px solid #D19AFF;
    image: none;
}

QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QTextEdit, QPlainTextEdit {
    background-color: #151920;
    color: #F1F3F5;
    border: 1px solid #303642;
    border-radius: 5px;
    padding: 5px 7px;
    selection-background-color: #5E553B;
    selection-color: #F1F3F5;
}

QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover,
QTextEdit:hover, QPlainTextEdit:hover {
    border-color: #4A5361;
}

QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QTextEdit:focus, QPlainTextEdit:focus {
    border: 1px solid #BDA66B;
}

QComboBox::drop-down, QSpinBox::up-button, QSpinBox::down-button,
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {
    background-color: #191D25;
    border: none;
}

QComboBox QAbstractItemView {
    background-color: #151920;
    color: #E7EAEE;
    border: 1px solid #3B424E;
    selection-background-color: #252A33;
    selection-color: #F3E6BF;
}

/* Tabs, lists and tables */
QScrollArea {
    background: transparent;
    border: none;
}

QScrollArea QWidget#qt_scrollarea_viewport,
QScrollArea > QWidget > QWidget {
    background-color: transparent;
}

QTabWidget::pane {
    border: 1px solid #252A33;
    background-color: #12151B;
    border-radius: 7px;
}

QTabBar::tab {
    background-color: #0D0D0D;
    color: #8F98A6;
    padding: 7px 14px;
    border: 1px solid #252A33;
    border-bottom: none;
    border-top-left-radius: 5px;
    border-top-right-radius: 5px;
    margin-right: 2px;
    font-size: 11px;
    font-weight: 700;
}

QTabBar::tab:selected {
    background-color: #182A3A;
    color: #C6EBFF;
    border-color: #4C9CD0;
    border-bottom: 2px solid #66C9FF;
}

QTabBar::tab:hover {
    color: #E7EAEE;
    background-color: #191D25;
}

QTabBar::tab:focus {
    border-color: #BDA66B;
}

QListWidget, QTableWidget, QTreeWidget {
    background-color: #12151B;
    alternate-background-color: #151920;
    border: 1px solid #252A33;
    border-radius: 5px;
    padding: 4px;
    font-size: 11px;
    color: #B8BEC8;
    gridline-color: #252A33;
    outline: 0;
}

QListWidget::item {
    min-height: 22px;
    padding: 3px 7px;
    border-bottom: 1px solid #1E232B;
}

QListWidget::item:hover, QTableWidget::item:hover, QTreeWidget::item:hover {
    background-color: #191D25;
}

QListWidget::item:selected, QTableWidget::item:selected, QTreeWidget::item:selected {
    background-color: #252A33;
    color: #F3E6BF;
    border-left: 2px solid #BDA66B;
}

QHeaderView::section {
    background-color: #191D25;
    color: #AAB2BE;
    font-size: 10px;
    font-weight: 700;
    border: none;
    border-right: 1px solid #303642;
    border-bottom: 1px solid #303642;
    padding: 5px 6px;
}

QTableCornerButton::section {
    background-color: #191D25;
    border: 1px solid #303642;
}

QProgressBar {
    background-color: #191D25;
    border: 1px solid #303642;
    border-radius: 4px;
    color: #B8BEC8;
    text-align: center;
}

QProgressBar::chunk {
    background-color: #BDA66B;
    border-radius: 3px;
}

/* Scrollbars */
QScrollBar:vertical {
    background-color: #0D0D0D;
    width: 10px;
    margin: 0;
}

QScrollBar::handle:vertical {
    background-color: #303642;
    min-height: 28px;
    border-radius: 4px;
    margin: 2px;
}

QScrollBar::handle:vertical:hover {
    background-color: #4A5361;
}

QScrollBar:horizontal {
    background-color: #0C0E12;
    height: 10px;
    margin: 0;
}

QScrollBar::handle:horizontal {
    background-color: #303642;
    min-width: 28px;
    border-radius: 4px;
    margin: 2px;
}

QScrollBar::handle:horizontal:hover {
    background-color: #4A5361;
}

QScrollBar::add-line, QScrollBar::sub-line,
QScrollBar::add-page, QScrollBar::sub-page {
    background: none;
    border: none;
}

QSplitter::handle {
    background: transparent;
    width: 0px;
    height: 0px;
    border: none;
}

QSplitter::handle:hover {
    background: transparent;
}

QToolTip {
    background-color: #191D25;
    color: #F1F3F5;
    border: 1px solid #4A5361;
    border-radius: 4px;
    padding: 5px 7px;
    font-size: 11px;
}

/* Final monochrome pass: keep every interactive surface readable. */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QTextEdit, QPlainTextEdit,
QListWidget, QTableWidget, QTreeWidget {
    background-color: #151515;
    border-color: #3A3A3A;
    color: #F1F1F1;
}

QTabBar::tab {
    background-color: #0D0D0D;
    color: #A8A8A8;
    border-color: #3A3A3A;
}

QTabBar::tab:selected {
    background-color: #202020;
    color: #FFFFFF;
    border-bottom-color: #F1F1F1;
}

QHeaderView::section {
    background-color: #242424;
    color: #E2E2E2;
    border-color: #3A3A3A;
}

QScrollBar::handle:vertical, QScrollBar::handle:horizontal {
    background-color: #5A5A5A;
}

QToolTip {
    background-color: #242424;
    border-color: #8A8A8A;
}

QLabel.state-pill-active, QLabel.state-pill-inactive,
QLabel.conf-insufficient, QLabel.conf-learning, QLabel.conf-ready {
    color: #F1F1F1;
    background-color: #242424;
    border-color: #5A5A5A;
}

QPushButton:focus, QPushButton:pressed, QCheckBox::indicator:hover,
QCheckBox::indicator:focus, QLineEdit:focus, QComboBox:focus,
QSpinBox:focus, QDoubleSpinBox:focus, QTextEdit:focus, QPlainTextEdit:focus {
    border-color: #F1F1F1;
}

QProgressBar::chunk {
    background-color: #C8C8C8;
}

/* Accent pass: black remains the base, while key states use clear colours. */
QMainWindow, QDialog {
    background-color: #080A0F;
    background: qradialgradient(cx: 0.78, cy: 0.14, radius: 1.1,
                                fx: 0.72, fy: 0.10,
                                stop: 0 #412078, stop: 0.23 #1B1237,
                                stop: 0.58 #0D0C1C, stop: 1 #080A0F);
}
QWidget#central_widget {
    background: qradialgradient(cx: 0.82, cy: 0.08, radius: 1.25,
                                fx: 0.76, fy: 0.08,
                                stop: 0 #32145E, stop: 0.25 #17112F,
                                stop: 0.62 #0C0B19, stop: 1 #080A0F);
}
QWidget { color: #E8F1FA; }
QFrame.sidebar-panel, QFrame.card, QGroupBox {
    background-color: #121020;
    border-color: #3B2A62;
}
QFrame.card-highlight { background-color: #1B1232; border-color: #6947A1; }
QFrame.banner-warning { background-color: #241D12; border-color: #D49A35; }
QLabel { color: #DCE9F5; }
QLabel.metric-value { color: #F5FAFF; }
QLabel.metric-label { color: #8FAAC1; }

QPushButton {
    min-height: 20px;
    background-color: #1A142B;
    color: #F3EBFF;
    border: 1px solid #59417A;
    padding: 6px 11px;
}
QPushButton:hover { background-color: #2C1D4A; border-color: #C080FF; color: #FFFFFF; }
QPushButton:focus { border-color: #C080FF; }
QPushButton:pressed { background-color: #171028; border-color: #A965FF; }
QPushButton:checked { background-color: #3C1D63; border-color: #D19AFF; color: #FFFFFF; }
QPushButton:disabled { background-color: #10151D; color: #7A8CA0; border-color: #263545; }

QPushButton#btn_start { background-color: #155B3B; border-color: #52E39A; }
QPushButton#btn_start:hover, QPushButton#btn_start:focus { background-color: #1D7A4F; border-color: #8BFFC3; }
QPushButton#btn_pause { background-color: #634716; border-color: #FFD05A; }
QPushButton#btn_pause:hover, QPushButton#btn_pause:focus { background-color: #865F1D; border-color: #FFE79A; }
QPushButton#btn_stop { background-color: #682534; border-color: #FF7083; }
QPushButton#btn_stop:hover, QPushButton#btn_stop:focus { background-color: #8B3044; border-color: #FFB0BA; }
QPushButton#btn_pause:disabled, QPushButton#btn_stop:disabled { background-color: #14171D; border-color: #2B3440; }

QPushButton#btn_calibration { background-color: #2B1A56; border-color: #8F63FF; }
QPushButton#btn_calibration:hover { background-color: #42277D; border-color: #C4A8FF; }
QPushButton#btn_dataset { background-color: #4C145B; border-color: #EE70FF; }
QPushButton#btn_dataset:hover { background-color: #702080; border-color: #FFB2FF; }
QPushButton#btn_raw { background-color: #163C46; border-color: #40D5D0; }
QPushButton#btn_raw:hover { background-color: #1C5961; border-color: #8AFFF4; }
QPushButton#btn_replay { background-color: #26304D; border-color: #8297FF; }
QPushButton#btn_replay:hover { background-color: #34436B; border-color: #B6C2FF; }
QPushButton#btn_scan { background-color: #3A2B14; border-color: #F0B84A; }
QPushButton#btn_scan:hover { background-color: #61471D; border-color: #FFE09A; }
QPushButton#btn_dbg_off { background-color: #18202B; border-color: #71859A; }
QPushButton#btn_dbg_compact { background-color: #1A3A4A; border-color: #4AD7E8; }
QPushButton#btn_dbg_full { background-color: #3A2354; border-color: #C084FF; }
QPushButton#btn_dbg_off:hover, QPushButton#btn_dbg_compact:hover, QPushButton#btn_dbg_full:hover {
    background-color: #29445B; border-color: #FFFFFF;
}

QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QTextEdit, QPlainTextEdit,
QListWidget, QTableWidget, QTreeWidget {
    background-color: #0F0D1A;
    color: #F0E9FA;
    border-color: #3A2A58;
    selection-background-color: #4C2672;
    selection-color: #FFFFFF;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QTextEdit:focus, QPlainTextEdit:focus { border-color: #4E7F9E; }
QTabBar::tab { background-color: #0A0912; color: #A995BC; border-color: #302242; }
QTabBar::tab:selected { background-color: #10283C; color: #D9ECF7; border-color: #4E7F9E; border-bottom-color: #3E86A8; }
QTabBar::tab:hover { background-color: #0A1520; color: #FFFFFF; }
QListWidget::item:selected, QTableWidget::item:selected, QTreeWidget::item:selected {
    background-color: #1B4056; color: #FFFFFF; border-left-color: #39D5FF;
}
QHeaderView::section { background-color: #211531; color: #E0C8F1; border-color: #493266; }
QProgressBar { background-color: #0F0D1A; border-color: #3A2A58; }
QProgressBar::chunk { background-color: #4E7F9E; }
QScrollBar:vertical, QScrollBar:horizontal { background-color: #080A0F; }
QScrollBar::handle:vertical, QScrollBar::handle:horizontal { background-color: #34516A; }
QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover { background-color: #39D5FF; }
QSplitter::handle { background: transparent; width: 0px; height: 0px; }
QSplitter::handle:hover { background: transparent; }
QToolTip { background-color: #0A1520; color: #D6E6F2; border-color: #4E7F9E; }
QLabel.state-pill-active { color: #86FFC0; background-color: #123B2A; border-color: #3FBD7B; }
QLabel.state-pill-inactive { color: #A5B8C9; background-color: #151E29; border-color: #355067; }
QLabel.conf-insufficient { color: #FFB3BD; background-color: #421D29; border-color: #C4586D; }
QLabel.conf-learning { color: #FFE19A; background-color: #443218; border-color: #C59639; }
QLabel.conf-ready { color: #9AFFC9; background-color: #123B2A; border-color: #3FBD7B; }
"""

# Keep the visual layer in QSS so it can be tuned without touching application
# logic.  The embedded stylesheet above is retained as a safe fallback.
_COSMIC_QSS = Path(__file__).with_name("styles") / "cosmic.qss"
try:
    DARK_STYLESHEET += "\n" + _COSMIC_QSS.read_text(encoding="utf-8")
except OSError:
    pass


class Theme:
    """Shared calm-cosmic colours used by custom painters and overlays.

    The values live in `BASE_PALETTE` (below) so there is exactly one copy of
    each hex; they are installed onto this class at import time and replaced by
    `apply_theme` whenever the user picks another preset.
    """

    BG: str
    PANEL_PRIMARY: str
    PANEL_SECONDARY: str
    BORDER: str
    BORDER_HOVER: str
    WHITE: str
    LIGHT_GRAY: str
    DARK_GRAY: str
    ACCENT: str
    SUCCESS: str
    WARNING: str
    ERROR: str


def apply_dark_titlebar(widget) -> bool:
    """Ask DWM for a dark title bar (and rounded corners) on `widget`'s window."""
    try:
        import ctypes

        hwnd = int(widget.winId())
        if not hwnd:
            return False
        dark = ctypes.c_int(1)
        size = ctypes.sizeof(dark)
        # 20 = DWMWA_USE_IMMERSIVE_DARK_MODE, present since Windows 10 20H1.
        # Builds before that only know the undocumented 19; a rejected 20 used
        # to leave those title bars white, so fall back instead of giving up.
        if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark), size) != 0:
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 19, ctypes.byref(dark), size)
        rounded = ctypes.c_int(2)  # DWMWA_WINDOW_CORNER_PREFERENCE: round
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, 33, ctypes.byref(rounded), ctypes.sizeof(rounded)
        )
        return True
    except Exception:
        return False


class DarkDialogFilter(QObject):
    """Gives one dialog a dark title bar and rounded corners on Windows 11.

    Install it with `install_dark_titlebar(dialog)`, never on the whole
    application: `apply_dark_titlebar` needs the window handle, which only
    exists once the dialog is shown, so the filter has to wait for `Show`.
    """

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Type.Show and isinstance(obj, QDialog):
            apply_dark_titlebar(obj)
        return False


def install_dark_titlebar(dialog) -> DarkDialogFilter:
    """Attach the `Show` handler to a single dialog.

    The filter used to be installed on the QApplication, so *every* event of
    *every* widget - each repaint, each mouse move - cost a call into Python
    that only ever acted on `QDialog` + `Show`.  At the preview's 60 fps that is
    thousands of pointless calls per second; installing it per dialog removes
    all of them.  The dialog owns the filter, so it cannot be collected first.
    """
    filt = DarkDialogFilter(dialog)
    dialog.installEventFilter(filt)
    return filt


# ---------------------------------------------------------------------------
# USER CUSTOMIZATION
#
# The skin is one large stylesheet with a lot of hand-picked hex values.  Rather
# than maintaining a second palette, the Settings tab retints the existing one:
# every chromatic chrome hue (surfaces, borders, accent frames) is rotated
# towards the chosen hue, while semantic colours (green START, red STOP, yellow
# warning) and light, near-neutral text keep theirs.  Font sizes are scaled
# separately so the whole UI can grow or shrink without touching layout code.
# ---------------------------------------------------------------------------

# Hue of the stock accent itself.  The shipped skin is violet, not cyan: the
# accent layer's button border (#59417A) sits at 265 and its hover border
# (#C080FF) at 270, so 270 is the only value at which "the default preset"
# and "do not retint" are the same statement.  It used to be 197 (the cyan of
# an older palette), which meant every step of the hue slider started from a
# hue the window did not actually use and flung the surfaces into blue.
DEFAULT_HUE = 270

THEME_PRESETS = {
    "Космос (по умолчанию)": (DEFAULT_HUE, 1.00, 1.00),
    "Изумруд": (152, 1.05, 1.02),
    "Неон": (186, 1.35, 1.10),
    # Violet is the stock hue now, so "Пурпур" moves to the magenta side to
    # stay a visible choice instead of a no-op.
    "Пурпур": (315, 1.05, 1.00),
    "Закат": (24, 0.95, 1.05),
    # Graphite is "the stock skin with the colour drained out": it must keep
    # the stock hue, otherwise the desaturation drags the chrome into blue.
    "Графит": (DEFAULT_HUE, 0.25, 0.95),
}

# Palette for custom painters (`Theme.*`), mirroring the accent layer of the
# stylesheet so previews and overlays are drawn in the same colour as the rest
# of the window.
BASE_PALETTE = {
    "BG": "#080A0F",
    "PANEL_PRIMARY": "#121020",
    "PANEL_SECONDARY": "#1A142B",
    "BORDER": "#3B2A62",
    "BORDER_HOVER": "#6947A1",
    "WHITE": "#F3EBFF",
    "LIGHT_GRAY": "#DCE9F5",
    "DARK_GRAY": "#8FAAC1",
    "ACCENT": "#C080FF",
    "SUCCESS": "#4C765E",
    "WARNING": "#806D3E",
    "ERROR": "#8A4D5B",
}

# `Theme` mirrors the palette (see the class above); one copy of the hex values
# keeps the stylesheet and the painters from drifting apart.
for _name, _hex in BASE_PALETTE.items():
    setattr(Theme, _name, _hex)
del _name, _hex

# Hues that belong to the chrome (blue -> cyan -> violet -> magenta).
# Green/red/yellow are semantic and must survive any theme.  The lower bound is
# 160, not 150: the START button (#173D2A) sits exactly at 150 and used to be
# repainted red or violet while its green hover stayed green.  The upper bound
# is 300, not 290: the dataset button's frame (#EE70FF) is at 293 and its hover
# frame (#FFB2FF) at 300, so with 290 the button became two-coloured - a green
# body with a magenta frame.
_COOL_HUE_RANGE = (160.0, 300.0)
# Fallback for colours whose property is unknown (painters, rgba gradients):
# a value that is both light and near-neutral is treated as text.  Inside the
# stylesheet the property itself decides - see `_retint_stylesheet` - because
# lightness alone cannot: #C080FF (hover border) and #F3EBFF (button text) are
# both pale, and #B6C2FF (replay hover border) is as neutral as #8FAAC1 (label).
_SURFACE_LIGHTNESS = 0.55
_TEXT_CHROMA = 0.30  # see `_chroma`
_MIN_CHROMA = 0.06  # greys below this are never part of the accent layer

_HEX_RE = re.compile(r"#([0-9a-fA-F]{6})\b")
# Where a value sits: `color:` / `selection-color:` declarations are text and
# keep their hue; any other declaration value is chrome and follows the preset.
# A lookbehind regex was measurably slower here than this plain scan, and the
# retint runs on every slider tick.
_COLOR_COLON_RE = re.compile(r"color\s*:")
_SEPARATOR_RE = re.compile(r"[:;{}]")
_RGBA_RE = re.compile(
    r"rgba\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*([0-9.]+)\s*\)"
)
_FONT_RE = re.compile(r"font-size\s*:\s*(\d+(?:\.\d+)?)px")

# Appended last: same selectors as the skin, only tighter metrics.
COMPACT_QSS = """
QPushButton { min-height: 16px; padding: 2px 6px; }
QPushButton#btn_start, QPushButton#btn_pause, QPushButton#btn_stop,
QPushButton#btn_raw, QPushButton#btn_replay, QPushButton#btn_scan,
QPushButton#btn_calibration, QPushButton#btn_dataset,
QPushButton#btn_dbg_off, QPushButton#btn_dbg_compact, QPushButton#btn_dbg_full {
    padding: 3px 5px;
}
QComboBox, QLineEdit, QSpinBox { padding: 1px 4px; }
QTabBar::tab { padding: 2px 8px; }
QTableWidget::item { padding: 1px; }
QFrame.glass-panel, QFrame.glass-tile { padding: 2px; }
"""


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _chroma(r: int, g: int, b: int) -> float:
    """HSV saturation: 0.0 for a grey, ~1.0 for a fully saturated colour.

    Not the HLS saturation `colorsys` returns: that one is 1.0 for *any*
    near-white tint, so pale text (#F3EBFF, HLS s = 1.0) would look exactly as
    saturated as a pale accent border (#C080FF).  Chroma separates them 0.08
    versus 0.50, which is what the tint needs to leave text alone.
    """
    high = max(r, g, b)
    if high <= 0:
        return 0.0
    return (high - min(r, g, b)) / high


def is_stock_theme(hue: int = DEFAULT_HUE, saturation: float = 1.0, brightness: float = 1.0) -> bool:
    """True when these settings describe the shipped skin, i.e. nothing to do."""
    return (
        int(hue) % 360 == DEFAULT_HUE
        and abs(saturation - 1.0) < 1e-3
        and abs(brightness - 1.0) < 1e-3
    )


def _retint_stylesheet(text: str, hue: int, saturation: float, brightness: float) -> str:
    """Applies the preset to every colour value, declaration by declaration.

    Text and chrome are separated by the property a value belongs to, not by
    its lightness: `color: #C6EBFF` keeps its hue, `border-color: #B6C2FF` and
    every other value follow the preset.  To stay fast the separators of the
    sheet are collected once and each colour is classified with a binary
    search, so the preview still rebuilds in a few milliseconds while the hue
    slider is being dragged.
    """
    separators = [match.start() for match in _SEPARATOR_RE.finditer(text)]
    text_colons: set[int] = set()
    for match in _COLOR_COLON_RE.finditer(text):
        start = match.start()
        if start:
            before = text[start - 1]
            if before.isalnum() or before in "-_":
                # `background-color:` / `border-color:` are chrome; only the
                # foreground `selection-color:` is text.
                if not text[max(0, start - 10):start].endswith("selection-"):
                    continue
        text_colons.add(match.end() - 1)

    tinted: dict[tuple[str, bool], str] = {}

    def _value(match: re.Match) -> str:
        index = bisect.bisect_left(separators, match.start()) - 1
        if index < 0 or text[separators[index]] != ":":
            # Not a declaration value: an object id in a selector or a hex in a
            # comment.  Rewriting it would corrupt the selector.
            return match.group(0)
        is_text = separators[index] in text_colons
        key = (match.group(1).upper(), is_text)
        result = tinted.get(key)
        if result is None:
            result = _tint_hex("#" + match.group(1), hue, saturation, brightness, is_text)
            tinted[key] = result
        return result

    return _HEX_RE.sub(_value, text)


def _tint_rgb(
    r: int,
    g: int,
    b: int,
    hue: int,
    saturation: float,
    brightness: float,
    text_context: bool | None = None,
):
    """Rotates a cool chrome colour towards *hue*; keeps text and semantics."""
    h, l, s = colorsys.rgb_to_hls(r / 255.0, g / 255.0, b / 255.0)
    hue_deg = h * 360.0
    chroma = _chroma(r, g, b)
    # Text keeps its hue.  Lightness alone cannot tell it from a pale accent
    # border (#C080FF has L=0.75 too), so the caller says which property the
    # value belongs to: `color:` is text, `border-color:` is chrome.  Where
    # the property is unknown (palette painters, gradients) fall back to
    # "light and nearly neutral", the only guess that works without context.
    if text_context is None:
        is_text = l >= _SURFACE_LIGHTNESS and chroma < _TEXT_CHROMA
    else:
        is_text = text_context
    if (
        chroma > _MIN_CHROMA
        and not is_text
        and _COOL_HUE_RANGE[0] <= hue_deg <= _COOL_HUE_RANGE[1]
    ):
        # Keep a little of the original spread so panels do not collapse into
        # one flat hue; the accent itself lands exactly on `hue`.
        hue_deg = (hue + (hue_deg - DEFAULT_HUE) * 0.35) % 360.0
        s = _clamp(s * saturation, 0.0, 1.0)
        h = hue_deg / 360.0
    if l < 0.33:
        l = _clamp(l * brightness, 0.0, 0.92)
    rr, gg, bb = colorsys.hls_to_rgb(h, l, s)
    return int(round(rr * 255)), int(round(gg * 255)), int(round(bb * 255))


def _tint_hex(
    value: str,
    hue: int,
    saturation: float,
    brightness: float,
    text_context: bool | None = None,
) -> str:
    raw = value.lstrip("#")
    if len(raw) != 6:
        return value
    try:
        r, g, b = int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16)
    except ValueError:
        return value
    nr, ng, nb = _tint_rgb(r, g, b, hue, saturation, brightness, text_context)
    return f"#{nr:02X}{ng:02X}{nb:02X}"


def build_stylesheet(
    hue: int = DEFAULT_HUE,
    saturation: float = 1.0,
    brightness: float = 1.0,
    font_scale: float = 1.0,
    density: str = "normal",
    base: str | None = None,
) -> str:
    """Returns the skin with the user's colours, text size and density applied."""
    text = DARK_STYLESHEET if base is None else base
    if not is_stock_theme(hue, saturation, brightness):
        text = _retint_stylesheet(text, hue, saturation, brightness)

        def _rgba(match: re.Match) -> str:
            r, g, b = (int(match.group(i)) for i in (1, 2, 3))
            nr, ng, nb = _tint_rgb(r, g, b, hue, saturation, brightness)
            return f"rgba({nr}, {ng}, {nb}, {match.group(4)})"

        text = _RGBA_RE.sub(_rgba, text)
    if abs(font_scale - 1.0) > 1e-3:
        text = _FONT_RE.sub(
            lambda m: f"font-size: {max(7, int(round(float(m.group(1)) * font_scale)))}px",
            text,
        )
    if str(density).lower() == "compact":
        text += "\n" + COMPACT_QSS
    return text


def apply_theme(hue: int = DEFAULT_HUE, saturation: float = 1.0, brightness: float = 1.0) -> dict:
    """Updates the shared painter palette used by previews and overlays.

    At the stock setting the palette is installed verbatim: `build_stylesheet`
    also skips the retint there, so Theme and the stylesheet keep describing
    the same colours instead of drifting apart by a few degrees.
    """
    stock = is_stock_theme(hue, saturation, brightness)
    for name, value in BASE_PALETTE.items():
        setattr(Theme, name, value if stock else _tint_hex(value, hue, saturation, brightness))
    return {name: getattr(Theme, name) for name in BASE_PALETTE}


_HUE_NAMES = (
    (15, "красный"),
    (45, "оранжевый"),
    (65, "жёлтый"),
    (95, "салатовый"),
    (145, "зелёный"),
    (165, "изумрудный"),
    (185, "бирюзовый"),
    (205, "голубой"),
    (235, "лазурный"),
    (265, "синий"),
    (290, "фиолетовый"),
    (320, "пурпурный"),
    (360, "розовый"),
)


def hue_name(hue: int) -> str:
    """Human name for a hue angle, used by the settings slider."""
    value = int(hue) % 360
    for limit, name in _HUE_NAMES:
        if value < limit:
            return name
    return "красный"
