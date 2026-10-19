"""
Calm cosmic theme for Rush Royale AI Assistant.

The theme intentionally keeps the existing dense desktop layout while unifying
color, typography, focus, and component states across the application.
"""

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
    width: 14px;
    height: 14px;
    border: 1px solid #3B424E;
    border-radius: 3px;
    background-color: #12151B;
}

QCheckBox::indicator:hover, QCheckBox::indicator:focus {
    border-color: #BDA66B;
}

QCheckBox::indicator:checked {
    background-color: #BDA66B;
    border: 1px solid #D3BE83;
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
    background-color: #191D25;
}

QSplitter::handle:hover {
    background-color: #3B424E;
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
QPushButton:disabled { background-color: #10151D; color: #617387; border-color: #263545; }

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
QSplitter::handle { background-color: #211633; }
QSplitter::handle:hover { background-color: #4E7F9E; }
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
    """Shared calm-cosmic colours used by custom painters and overlays."""

    BG = "#06080D"
    PANEL_PRIMARY = "#0B1119"
    PANEL_SECONDARY = "#101A26"
    BORDER = "#1E3448"
    BORDER_HOVER = "#3F7090"
    WHITE = "#E6EFF7"
    LIGHT_GRAY = "#C9D6E4"
    DARK_GRAY = "#8EA3B6"
    ACCENT = "#2E9CC9"
    SUCCESS = "#4C765E"
    WARNING = "#806D3E"
    ERROR = "#8A4D5B"


class DarkDialogFilter(QObject):
    """Gives every dialog a dark title bar and rounded corners on Windows 11."""

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Type.Show and isinstance(obj, QDialog):
            try:
                import ctypes

                hwnd = int(obj.winId())
                dark = ctypes.c_int(1)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, 20, ctypes.byref(dark), ctypes.sizeof(dark)
                )
                rounded = ctypes.c_int(2)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, 33, ctypes.byref(rounded), ctypes.sizeof(rounded)
                )
            except Exception:
                pass
        return False
