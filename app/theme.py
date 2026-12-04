"""全局浅色主题：强制 Fusion + 浅色调色板，避免系统深色主题下文字不可见。"""
from __future__ import annotations

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

STYLE_SHEET = """
QMainWindow, QWidget {
    background: #F5F6F8;
    color: #1C2833;
}
QTableWidget {
    background: #FFFFFF;
    alternate-background-color: #F7F8FA;
    color: #1C2833;
    gridline-color: #D0D5DB;
    border: 1px solid #C5CBD3;
}
QTableWidget::item {
    color: #1C2833;
    padding: 2px 4px;
}
QTableWidget::item:selected {
    background: #D6EAF8;
    color: #1C2833;
}
QHeaderView::section {
    background: #E8EBF0;
    color: #1C2833;
    border: 1px solid #C5CBD3;
    padding: 4px;
    font-weight: bold;
}
QLineEdit, QComboBox, QDateEdit, QPlainTextEdit {
    background: #FFFFFF;
    color: #1C2833;
    border: 1px solid #C5CBD3;
    border-radius: 3px;
    padding: 3px 6px;
    selection-background-color: #D6EAF8;
    selection-color: #1C2833;
}
QPushButton {
    background: #FFFFFF;
    color: #1C2833;
    border: 1px solid #B7BFC9;
    border-radius: 4px;
    padding: 5px 12px;
}
QPushButton:hover { background: #EEF2F7; }
QPushButton:pressed { background: #DDE5EE; }
QPushButton[actionRole="primary"]:enabled { color: #FFFFFF; background: #245DAD; border-color: #245DAD; }
QPushButton[actionRole="primary"]:enabled:hover { background: #1D519A; }
QPushButton[actionRole="primary"]:enabled:pressed { background: #184581; }
QPushButton[actionRole="success"]:enabled { color: #FFFFFF; background: #217052; border-color: #217052; }
QPushButton[actionRole="success"]:enabled:hover { background: #195E44; }
QPushButton[actionRole="success"]:enabled:pressed { background: #144B37; }
QPushButton[actionRole="danger"]:enabled { color: #912D34; background: #FFF2F2; border-color: #E8B3B6; }
QPushButton[actionRole="danger"]:enabled:hover { background: #FBE0E1; }
QPushButton[actionRole="danger"]:enabled:pressed { background: #F4C9CC; }
QPushButton[actionRole]:focus { border-color: #263849; }
QPushButton:disabled { color: #95A5A6; background: #F0F0F0; }
QLabel { color: #1C2833; background: transparent; }
QTabWidget::pane { border: 1px solid #C5CBD3; background: #F5F6F8; }
QTabBar::tab {
    background: #E8EBF0;
    color: #1C2833;
    padding: 8px 18px;
    border: 1px solid #C5CBD3;
    border-bottom: none;
}
QTabBar::tab:selected { background: #FFFFFF; font-weight: bold; }
QScrollBar:vertical { width: 10px; background: #F0F0F0; }
QScrollBar::handle:vertical { background: #C5CBD3; border-radius: 4px; min-height: 24px; }
QMessageBox { background: #F5F6F8; color: #1C2833; }
QToolTip {
    background: #FFFFFF;
    color: #1C2833;
    border: 1px solid #B7BFC9;
}
"""


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    pal = QPalette()
    pal.setColor(QPalette.Window, QColor("#F5F6F8"))
    pal.setColor(QPalette.WindowText, QColor("#1C2833"))
    pal.setColor(QPalette.Base, QColor("#FFFFFF"))
    pal.setColor(QPalette.AlternateBase, QColor("#F7F8FA"))
    pal.setColor(QPalette.Text, QColor("#1C2833"))
    pal.setColor(QPalette.Button, QColor("#FFFFFF"))
    pal.setColor(QPalette.ButtonText, QColor("#1C2833"))
    pal.setColor(QPalette.Highlight, QColor("#D6EAF8"))
    pal.setColor(QPalette.HighlightedText, QColor("#1C2833"))
    pal.setColor(QPalette.ToolTipBase, QColor("#FFFFFF"))
    pal.setColor(QPalette.ToolTipText, QColor("#1C2833"))
    pal.setColor(QPalette.PlaceholderText, QColor("#8A94A6"))
    app.setPalette(pal)
    app.setStyleSheet(STYLE_SHEET)
