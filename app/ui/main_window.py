from __future__ import annotations

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QMainWindow, QTabWidget

from .. import __version__
from ..paths import logo_ico_path, logo_path
from .categories_tab import CategoriesTab
from .invoices_tab import InvoicesTab
from .persons_tab import PersonsTab
from .settings_tab import SettingsTab


class MainWindow(QMainWindow):
    def __init__(self, db, config):
        super().__init__()
        self.setWindowTitle(f"发票整理器 V{__version__}（纯本地离线）")
        logo = logo_path()
        if not logo.exists():
            logo = logo_ico_path()
        if logo.exists():
            self.setWindowIcon(QIcon(str(logo)))
        self.resize(1280, 780)
        tabs = QTabWidget()
        self.invoices_tab = InvoicesTab(db, config)
        self.persons_tab = PersonsTab(db, config)
        self.categories_tab = CategoriesTab(db)
        self.settings_tab = SettingsTab(config, db)
        tabs.addTab(self.invoices_tab, "发票管理")
        tabs.addTab(self.persons_tab, "人员管理")
        tabs.addTab(self.categories_tab, "竞赛栏目")
        tabs.addTab(self.settings_tab, "设置")
        self.setCentralWidget(tabs)
        self.tabs = tabs
        self.tabs.currentChanged.connect(self._on_tab)

    def _on_tab(self, idx: int):
        w = self.tabs.widget(idx)
        if hasattr(w, "refresh"):
            w.refresh()
