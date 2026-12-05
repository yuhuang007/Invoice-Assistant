from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .. import excel_io
from .dialogs import PersonEditDialog
from .glass_buttons import ToolbarGroup
from .logo_footer import install_logo_overlay
from .progress import ProgressDialog
from .chinese import error_text


class PersonsTab(QWidget):
    def __init__(self, db, config, parent=None):
        super().__init__(parent)
        self.db = db
        self.config = config
        root = QVBoxLayout(self)

        toolbar = ToolbarGroup()
        top = QHBoxLayout(toolbar)
        top.setContentsMargins(8, 4, 4, 4)
        top.setSpacing(3)
        self.lbl_count = QLabel("当前人员总数：0")
        count_font = self.lbl_count.font()
        count_font.setPixelSize(16)
        count_font.setBold(True)
        self.lbl_count.setFont(count_font)
        self.lbl_count.setContentsMargins(4, 4, 4, 4)
        top.addWidget(self.lbl_count)
        top.addStretch()
        self.ed_search = QLineEdit()
        self.ed_search.setPlaceholderText("搜索人员")
        self.ed_search.setToolTip("姓名、学号、银行卡号或工作室")
        self.ed_search.setClearButtonEnabled(True)
        self.ed_search.setMaximumWidth(260)
        self.ed_search.textChanged.connect(self.refresh)
        top.addWidget(self.ed_search)
        for text, slot, role in (
            ("新增", self._add, "primary"),
            ("编辑勾选项", self._edit, None),
            ("删除勾选项", self._del, "danger"),
            ("全选", self._check_all, None),
            ("清空勾选", self._uncheck_all, None),
            ("下载导入模板", self._download_template, None),
            ("批量导入", self._import, "primary"),
            ("导出人员表", self._export, "success"),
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

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ["选择", "姓名", "学号", "浦发银行卡号", "所在工作室号"]
        )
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
        self._rows = self.db.list_persons(self.ed_search.text())
        self.table.setRowCount(len(self._rows))
        for r, p in enumerate(self._rows):
            cb = QTableWidgetItem()
            cb.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            cb.setCheckState(Qt.Checked if p["id"] in checked_ids else Qt.Unchecked)
            cb.setText("")
            self.table.setItem(r, 0, cb)
            for c, v in enumerate(
                [p["name"], p.get("student_no") or "", p["bank_card"], p["studio"]], 1
            ):
                self.table.setItem(r, c, QTableWidgetItem(str(v)))
        self.lbl_count.setText(f"当前人员总数：{self.db.count_persons()}")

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
        dlg = PersonEditDialog(self)
        if dlg.exec():
            v = dlg.values()
            if not v["name"]:
                QMessageBox.warning(self, "提示", "姓名不能为空")
                return
            try:
                self.db.add_person(v["name"], v["student_no"], v["bank_card"], v["studio"])
            except Exception as e:
                QMessageBox.warning(self, "保存失败", error_text(e, "人员已存在或无法保存。"))
                return
            self.refresh()

    def _edit_person(self, p: dict):
        dlg = PersonEditDialog(self, p)
        if dlg.exec():
            v = dlg.values()
            try:
                self.db.update_person(
                    p["id"], v["name"], v["student_no"], v["bank_card"], v["studio"]
                )
            except Exception as e:
                QMessageBox.warning(self, "保存失败", error_text(e, "人员已存在或无法保存。"))
                return
            self.refresh()

    def _on_double(self, row: int, _col: int):
        if 0 <= row < len(self._rows):
            self._edit_person(self._rows[row])

    def _edit(self):
        sel = self._checked()
        if len(sel) != 1:
            QMessageBox.information(self, "提示", "编辑需要且仅需要勾选 1 人（或直接双击某行）")
            return
        self._edit_person(sel[0])

    def _del(self):
        sel = self._checked()
        if not sel:
            QMessageBox.information(self, "提示", "请先勾选要删除的人员")
            return
        names = "、".join(p["name"] for p in sel[:5]) + ("…" if len(sel) > 5 else "")
        if (
            QMessageBox.question(self, "确认", f"删除勾选的 {len(sel)} 人（{names}）？")
            == QMessageBox.Yes
        ):
            for p in sel:
                self.db.delete_person(p["id"])
            self.refresh()

    def _download_template(self):
        path, _ = QFileDialog.getSaveFileName(
            self,
            "保存人员导入模板",
            str(self.config.resolved_export_dir() / "人员导入模板.xlsx"),
            "电子表格 (*.xlsx)",
        )
        if not path:
            return
        try:
            excel_io.person_template_path(Path(path))
        except Exception as exc:
            QMessageBox.warning(self, "保存失败", error_text(exc, "无法保存人员模板。"))
            return
        QMessageBox.information(
            self, "完成", f"模板已保存（仅表头，无示例数据）：\n{path}"
        )

    def _import(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择人员表", "", "电子表格 (*.xlsx)")
        if not path:
            return
        try:
            rows = excel_io.import_persons(Path(path))
        except Exception as e:
            QMessageBox.warning(self, "读取失败", error_text(e, "无法读取人员表，请检查文件格式。"))
            return
        if not rows:
            QMessageBox.information(self, "提示", "未读取到任何人员数据（模板仅需从第 2 行开始填写）")
            return
        dlg = ProgressDialog("批量导入人员", len(rows), self)
        dlg.show()
        ok, skip = 0, 0
        cancelled = False
        for i, row in enumerate(rows, 1):
            dlg.update_progress(i, len(rows), f"正在导入：{row['name']}")
            QApplication.processEvents()
            if dlg.wasCanceled():
                cancelled = True
                break
            try:
                self.db.add_person(
                    row["name"], row["student_no"], row["bank_card"], row["studio"]
                )
                ok += 1
            except Exception:
                skip += 1
        dlg.finish()
        self.refresh()
        title = "导入已取消" if cancelled else "导入完成"
        summary = f"成功导入 {ok} 人，跳过重复/无效 {skip} 人"
        if cancelled:
            summary += f"，剩余 {len(rows) - ok - skip} 人未处理"
        QMessageBox.information(self, title, summary)

    def _export(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "导出人员表", str(self.config.resolved_export_dir() / "人员表.xlsx"), "电子表格 (*.xlsx)"
        )
        if not path:
            return
        dlg = ProgressDialog("导出人员表", 1, self)
        dlg.update_progress(0, 1, "正在写入电子表格…")
        dlg.show()
        persons = self.db.list_persons()
        try:
            excel_io.export_persons(persons, Path(path))
        except Exception as exc:
            dlg.finish()
            QMessageBox.warning(self, "导出失败", error_text(exc, "无法保存人员表。"))
            return
        dlg.update_progress(1, 1, f"已完成，共 {len(persons)} 人")
        dlg.finish()
        QMessageBox.information(self, "完成", f"已导出：\n{path}")
