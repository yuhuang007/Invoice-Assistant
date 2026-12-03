from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation
from unicodedata import normalize

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
)

from ..parse_invoice import normalize_invoice_number


class PersonEditDialog(QDialog):
    def __init__(self, parent=None, data: dict | None = None):
        super().__init__(parent)
        self.setWindowTitle("人员信息")
        form = QFormLayout(self)
        self.ed_name = QLineEdit()
        self.ed_no = QLineEdit()
        self.ed_card = QLineEdit()
        self.ed_studio = QLineEdit()
        form.addRow("姓名", self.ed_name)
        form.addRow("学号", self.ed_no)
        form.addRow("浦发银行卡号", self.ed_card)
        form.addRow("所在工作室号", self.ed_studio)
        if data:
            self.ed_name.setText(data.get("name", ""))
            self.ed_no.setText(data.get("student_no", ""))
            self.ed_card.setText(data.get("bank_card", ""))
            self.ed_studio.setText(data.get("studio", ""))
        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        form.addRow(btns)

    def values(self) -> dict:
        return {
            "name": self.ed_name.text().strip(),
            "student_no": self.ed_no.text().strip(),
            "bank_card": self.ed_card.text().strip(),
            "studio": self.ed_studio.text().strip(),
        }


class CategoryEditDialog(QDialog):
    def __init__(self, parent=None, data: dict | None = None):
        super().__init__(parent)
        self.setWindowTitle("竞赛栏目")
        form = QFormLayout(self)
        self.ed_name = QLineEdit()
        self.ed_note = QLineEdit()
        form.addRow("栏目名称", self.ed_name)
        form.addRow("栏目备注", self.ed_note)
        if data:
            self.ed_name.setText(data.get("name", ""))
            self.ed_note.setText(data.get("note", ""))
        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        form.addRow(btns)

    def values(self) -> dict:
        return {"name": self.ed_name.text().strip(), "note": self.ed_note.text().strip()}


class InvoiceEditDialog(QDialog):
    """编辑识别结果（金额等）。"""

    def __init__(self, parent=None, data: dict | None = None):
        super().__init__(parent)
        self.setWindowTitle("编辑发票识别信息")
        form = QFormLayout(self)
        self.ed_no = QLineEdit()
        self.ed_code = QLineEdit()
        self.ed_date = QLineEdit()
        self.ed_amount = QLineEdit()
        self.ed_seller = QLineEdit()
        self.ed_project = QLineEdit()
        self.ed_spec = QLineEdit()
        self.chk_total_confirmed = QCheckBox("已核对票面价税合计")
        form.addRow("发票号码", self.ed_no)
        form.addRow("发票代码（选填）", self.ed_code)
        self.ed_date.setPlaceholderText("例如：2026-12-03")
        form.addRow("开票日期", self.ed_date)
        form.addRow("金额（元，可为负）", self.ed_amount)
        form.addRow("开票方", self.ed_seller)
        form.addRow("项目名称", self.ed_project)
        form.addRow("品牌型号规格", self.ed_spec)
        if data and data.get("amount_needs_review"):
            form.addRow("", self.chk_total_confirmed)
        else:
            self.chk_total_confirmed.hide()
        if data:
            self.ed_no.setText(str(data.get("invoice_no") or ""))
            self.ed_code.setText(str(data.get("invoice_code") or ""))
            self.ed_date.setText(str(data.get("invoice_date") or ""))
            amt = data.get("amount")
            self.ed_amount.setText("" if amt is None else str(amt))
            self.ed_seller.setText(str(data.get("seller") or ""))
            self.ed_project.setText(str(data.get("project_name") or ""))
            self.ed_spec.setText(str(data.get("item_spec") or ""))
        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        form.addRow(btns)

    def accept(self):
        try:
            self.values()
        except ValueError as exc:
            QMessageBox.warning(self, "无法保存", str(exc))
            return
        super().accept()

    def values(self) -> dict:
        amt_txt = normalize("NFKC", self.ed_amount.text()).strip().replace("−", "-")
        amt = None
        if amt_txt:
            if not re.fullmatch(r"[+-]?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d{1,2})?", amt_txt):
                raise ValueError("请输入有效金额，最多两位小数。")
            try:
                amt = float(Decimal(amt_txt.replace(",", "")))
            except (InvalidOperation, OverflowError):
                raise ValueError("请输入有效金额。") from None
            if not -1e15 < amt < 1e15:
                raise ValueError("金额超出可保存范围。")
        raw_number = self.ed_no.text().strip()
        invoice_no = normalize_invoice_number(raw_number)
        if raw_number and not invoice_no:
            raise ValueError("发票号码应为 8 至 24 位数字。")
        raw_code = self.ed_code.text().strip()
        code = normalize_invoice_number(raw_code)
        if raw_code and len(code) not in (10, 12):
            raise ValueError("发票代码应为 10 或 12 位数字。")
        date_text = self.ed_date.text().strip()
        if date_text:
            try:
                if date.fromisoformat(date_text).isoformat() != date_text:
                    raise ValueError
            except ValueError:
                raise ValueError("请输入有效的开票日期，例如：2026-12-03。") from None
        result = {
            "invoice_no": invoice_no,
            "invoice_code": code,
            "invoice_date": date_text,
            "amount": amt,
            "seller": self.ed_seller.text().strip(),
            "project_name": self.ed_project.text().strip(),
            "item_spec": self.ed_spec.text().strip(),
        }
        if amt is not None and self.chk_total_confirmed.isChecked():
            result["amount_needs_review"] = 0
        return result


class AssociateDialog(QDialog):
    """为新导入或已选发票配置报销人员。"""

    def __init__(self, parent, db, count: int, *, rebind=False, current=None):
        super().__init__(parent)
        self.rebind = rebind
        action = "绑定／更换人员" if rebind else "发票信息关联"
        self.setWindowTitle(f"{action}（{count} 张）")
        self.setMinimumWidth(480)
        root = QVBoxLayout(self)
        form = QFormLayout()
        self.combo_person = QComboBox()
        self.combo_person.addItem("（手动输入）", None)
        for p in db.list_persons():
            label = f"{p['name']} | 学号 {p.get('student_no') or '-'} | {p['bank_card']} | {p['studio']}"
            self.combo_person.addItem(label, p)
        form.addRow("从人员库选择", self.combo_person)
        self.ed_name = QLineEdit()
        self.ed_card = QLineEdit()
        self.ed_studio = QLineEdit()
        if current:
            self.ed_name.setText(current["person_name"])
            self.ed_card.setText(current["bank_card"])
            self.ed_studio.setText(current["studio"])
        form.addRow("姓名", self.ed_name)
        form.addRow("浦发银行卡号", self.ed_card)
        form.addRow("所在工作室", self.ed_studio)
        if not rebind:
            self.combo_cat = QComboBox()
            self.combo_cat.addItem("（不选）", None)
            for c in db.list_categories():
                note = f" - {c['note']}" if c.get("note") else ""
                self.combo_cat.addItem(f"{c['name']}{note}", c)
            form.addRow("竞赛栏目（选填）", self.combo_cat)
        root.addLayout(form)
        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Ok).setText("确认关联")
        btns.button(QDialogButtonBox.Cancel).setText("取消")
        btns.accepted.connect(self._on_ok)
        btns.rejected.connect(self.reject)
        root.addWidget(btns)
        self.combo_person.currentIndexChanged.connect(self._on_person)

    def _on_person(self):
        p = self.combo_person.currentData()
        if p:
            self.ed_name.setText(p["name"])
            self.ed_card.setText(p["bank_card"])
            self.ed_studio.setText(p["studio"])

    def _on_ok(self):
        from PySide6.QtWidgets import QMessageBox

        if not self.ed_name.text().strip():
            QMessageBox.warning(self, "提示", "请填写或选择姓名")
            return
        self.accept()

    def values(self) -> dict:
        values = {
            "person_name": self.ed_name.text().strip(),
            "bank_card": self.ed_card.text().strip(),
            "studio": self.ed_studio.text().strip(),
        }
        if not self.rebind:
            cat = self.combo_cat.currentData()
            values["category_id"] = cat["id"] if cat else None
        return values


class TitleDialog(QDialog):
    def __init__(self, parent=None, title: str = ""):
        super().__init__(parent)
        self.setWindowTitle("报销单标题")
        form = QFormLayout(self)
        self.ed = QLineEdit(title)
        form.addRow("标题", self.ed)
        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        form.addRow(btns)

    def title(self) -> str:
        return self.ed.text().strip()
