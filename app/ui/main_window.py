from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QKeySequence, QPainter, QPalette, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QStyle, QStyleOptionToolButton, QTabWidget, QToolButton, QVBoxLayout, QWidget,
)

from .. import __version__
from ..paths import logo_ico_path, logo_path
from ..theme import apply_theme
from .categories_tab import CategoriesTab
from .glass_buttons import GlassTabBar, keyboard_focus_visible
from .invoices_tab import InvoicesTab
from .persons_tab import PersonsTab
from .settings_tab import SettingsTab


class _AppearanceButton(QToolButton):
    def sizeHint(self):
        return QSize(32, 32)

    def paintEvent(self, event):
        option = QStyleOptionToolButton()
        self.initStyleOption(option)
        option.state &= ~QStyle.State_On
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.Antialiasing)
            focused = keyboard_focus_visible(self)
            if option.state & (QStyle.State_MouseOver | QStyle.State_Sunken) or focused:
                bounds = QRectF(self.rect()).adjusted(2, 2, -2, -2)
                edge = QPen(self.palette().color(QPalette.Link), 1, Qt.DotLine) if focused else Qt.NoPen
                painter.setPen(edge)
                painter.setBrush(self.palette().brush(QPalette.Button))
                painter.drawRoundedRect(bounds, 8, 8)
            self.style().drawControl(QStyle.CE_ToolButtonLabel, option, painter, self)
        finally:
            painter.end()


class MainWindow(QMainWindow):
    def __init__(self, db, config):
        super().__init__()
        self.setWindowTitle(f"发票整理器 V{__version__}（纯本地离线）")
        logo = logo_ico_path()
        if not logo.exists():
            logo = logo_path()
        if logo.exists():
            self.setWindowIcon(QIcon(str(logo)))
        self.resize(1280, 780)
        tabs = QTabWidget()
        tabs.setTabBar(GlassTabBar())
        self.invoices_tab = InvoicesTab(db, config)
        self.persons_tab = PersonsTab(db, config)
        self.categories_tab = CategoriesTab(db)
        self.settings_tab = SettingsTab(config, db)
        tabs.addTab(self.invoices_tab, "发票管理")
        tabs.addTab(self.persons_tab, "人员管理")
        tabs.addTab(self.categories_tab, "竞赛栏目")
        tabs.addTab(self.settings_tab, "设置")
        shell = QWidget()
        layout = QVBoxLayout(shell)
        layout.setContentsMargins(12, 3, 12, 0)
        layout.addWidget(tabs)
        self.setCentralWidget(shell)
        self.tabs = tabs
        self.appearance_toggle = _AppearanceButton()
        self.appearance_toggle.setObjectName("appearanceToggle")
        self.appearance_toggle.setCheckable(True)
        self.appearance_toggle.setAutoRaise(True)
        self.appearance_toggle.setFixedSize(self.appearance_toggle.sizeHint())
        self.appearance_toggle.setIconSize(QSize(18, 18))
        tabs.setCornerWidget(self.appearance_toggle, Qt.TopRightCorner)
        self.appearance_toggle.setChecked(bool(QApplication.instance().property("darkAppearance")))
        self._update_appearance_icon(self.appearance_toggle.isChecked())
        self.appearance_toggle.toggled.connect(self._switch_appearance)
        self.tabs.currentChanged.connect(self._on_tab)
        self._search_fields = {
            self.invoices_tab: self.invoices_tab.ed_kw,
            self.persons_tab: self.persons_tab.ed_search,
            self.categories_tab: self.categories_tab.ed_search,
        }
        for page, field in self._search_fields.items():
            field.setAccessibleName(tabs.tabText(tabs.indexOf(page)) + "搜索")
        self._find = QShortcut(QKeySequence(QKeySequence.StandardKey.Find), self)
        self._find.activated.connect(self._focus_search)

    def _focus_search(self):
        if field := self._search_fields.get(self.tabs.currentWidget()):
            field.setFocus(Qt.ShortcutFocusReason)
            field.selectAll()

    def _switch_appearance(self, dark):
        apply_theme(QApplication.instance(), dark)
        self._update_appearance_icon(dark)

    def _update_appearance_icon(self, dark):
        label = "切换到浅色主题" if dark else "切换到深色主题"
        self.appearance_toggle.setAccessibleName(label)
        self.appearance_toggle.setToolTip(label)
        icon = QPixmap(36, 36)
        icon.setDevicePixelRatio(2)
        icon.fill(Qt.transparent)
        painter = QPainter(icon)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor("#E8E8F0" if dark else "#3D3D49"), 1.4))
        if dark:
            painter.drawEllipse(6, 6, 6, 6)
            for x, y, x2, y2 in ((9, 1, 9, 4), (9, 14, 9, 17), (1, 9, 4, 9), (14, 9, 17, 9),
                                  (3, 3, 5, 5), (13, 13, 15, 15), (3, 15, 5, 13), (13, 5, 15, 3)):
                painter.drawLine(x, y, x2, y2)
        else:
            painter.drawArc(3, 2, 13, 13, 64 * 16, 247 * 16)
            painter.drawArc(7, 0, 12, 12, 146 * 16, 144 * 16)
        painter.end()
        self.appearance_toggle.setIcon(QIcon(icon))

    def _on_tab(self, idx: int):
        w = self.tabs.widget(idx)
        if w in self._search_fields:
            w.refresh_if_changed()
