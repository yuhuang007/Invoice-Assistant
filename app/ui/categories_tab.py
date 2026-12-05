from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .dialogs import CategoryEditDialog
from .glass_buttons import ToolbarGroup
from .logo_footer import install_logo_overlay


class CategoriesTab(QWidget):
    def __init__(self, db, parent=None):
        super().__init__(parent)
        self.db = db
        root = QVBoxLayout(self)
        toolbar = ToolbarGroup()
        top = QHBoxLayout(toolbar)
        top.setContentsMargins(8, 4, 4, 4)
        top.setSpacing(3)
        self.ed_search = QLineEdit()
        self.ed_search.setPlaceholderText("按名称/备注搜索")
        self.ed_search.setClearButtonEnabled(True)
        self.ed_search.textChanged.connect(self.refresh)
        top.addWidget(self.ed_search)
        top.addStretch()
        for text, slot, role in (
            ("新增", self._add, "primary"),
            ("编辑勾选项", self._edit, None),
            ("删除勾选项", self._del, "danger"),
            ("全选", self._check_all, None),
            ("清空勾选", self._uncheck_all, None),
        ):
            b = QPushButton(text)
            if role:
                b.setProperty("actionRole", role)
            b.setProperty("toolbarItem", True)
            if slot == self._add:
                b.setProperty("toolbarProminent", True)
            b.clicked.connect(slot)
            top.addWidget(b)
        root.addWidget(toolbar)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["选择", "竞赛栏目名称", "栏目备注"])
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(QHeaderView.Stretch)
        hdr.setSectionResizeMode(0, QHeaderView.Fixed)
        self.table.setColumnWidth(0, 40)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(29)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.cellDoubleClicked.connect(self._on_double)
        root.addWidget(self.table)
        self._logo = install_logo_overlay(self)
        self._rows: list[dict] = []
        self.refresh()

    def refresh_if_changed(self):
        if self.db.change_token() != self._displayed_data:
            self.refresh(checked_ids={row["id"] for row in self._checked()})

    def refresh(self, *, checked_ids=()):
        self._displayed_data = self.db.change_token()
        self._rows = self.db.list_categories(self.ed_search.text())
        self.table.setRowCount(len(self._rows))
        for r, c in enumerate(self._rows):
            cb = QTableWidgetItem()
            cb.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            cb.setCheckState(Qt.Checked if c["id"] in checked_ids else Qt.Unchecked)
            self.table.setItem(r, 0, cb)
            self.table.setItem(r, 1, QTableWidgetItem(str(c["name"])))
            self.table.setItem(r, 2, QTableWidgetItem(str(c["note"])))

    def _checked(self) -> list[dict]:
        out = []
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 0)
            if it and it.checkState() == Qt.Checked:
                out.append(self._rows[r])
        return out

    def _check_all(self):
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 0)
            if it:
                it.setCheckState(Qt.Checked)

    def _uncheck_all(self):
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 0)
            if it:
                it.setCheckState(Qt.Unchecked)

    def _add(self):
        dlg = CategoryEditDialog(self)
        if dlg.exec():
            v = dlg.values()
            if not v["name"]:
                QMessageBox.warning(self, "提示", "栏目名称不能为空")
                return
            try:
                self.db.add_category(v["name"], v["note"])
            except Exception:
                QMessageBox.warning(self, "保存失败", "栏目已存在或无法保存。")
                return
            self.refresh()

    def _on_double(self, row: int, _col: int):
        if 0 <= row < len(self._rows):
            c = self._rows[row]
            dlg = CategoryEditDialog(self, c)
            if dlg.exec():
                v = dlg.values()
                self.db.update_category(c["id"], v["name"], v["note"])
                self.refresh()

    def _edit(self):
        sel = self._checked()
        if len(sel) != 1:
            QMessageBox.information(self, "提示", "编辑需要且仅需要勾选 1 条栏目（或直接双击某行）")
            return
        c = sel[0]
        dlg = CategoryEditDialog(self, c)
        if dlg.exec():
            v = dlg.values()
            self.db.update_category(c["id"], v["name"], v["note"])
            self.refresh()

    def _del(self):
        sel = self._checked()
        if not sel:
            QMessageBox.information(self, "提示", "请先勾选要删除的栏目")
            return
        names = "、".join(c["name"] for c in sel[:5]) + ("…" if len(sel) > 5 else "")
        if (
            QMessageBox.question(self, "确认", f"删除勾选的 {len(sel)} 条栏目（{names}）？")
            == QMessageBox.Yes
        ):
            for c in sel:
                self.db.delete_category(c["id"])
            self.refresh()
