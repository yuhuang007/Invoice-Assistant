from __future__ import annotations

import math
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock

from PySide6.QtCore import QDate, QEvent, QSize, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
    QFileDialog,
    QLineEdit,
    QGroupBox,
    QFormLayout,
    QGridLayout,
    QLayout,
    QSizePolicy,
    QStyledItemDelegate,
    QStyle,
    QButtonGroup,
)

from .. import excel_io
from ..db import ImportPreviewChanged, STATUS_EXPORTED, STATUS_PAID, STATUS_UNPAID
from ..invoice_files import archive_copy, check_input_size, file_hash, invoice_source
from ..ocr_engine import ENGINE, ExtractedInvoice
from ..parse_invoice import normalize_invoice_number
from .dialogs import AssociateDialog, InvoiceEditDialog, TitleDialog
from .glass_buttons import ToolbarGroup
from .logo_footer import install_logo_overlay
from .progress import ProgressDialog
from .chinese import error_text

FILE_EXTS = "发票文件 (*.pdf *.jpg *.jpeg *.png *.bmp *.tif *.tiff *.webp);;所有文件 (*.*)"
STATUS_DUPLICATES = "重复发票"


def _invoice_issues(invoice: dict) -> list[str]:
    issues = []
    if not normalize_invoice_number(invoice["invoice_no"]):
        issues.append("发票号码")
    try:
        date.fromisoformat(invoice["invoice_date"])
    except ValueError:
        issues.append("开票日期")
    if invoice["amount"] is None or not math.isfinite(invoice["amount"]):
        issues.append("金额")
    elif invoice["amount_needs_review"]:
        issues.append("价税合计未核对")
    for key, label in (("seller", "开票方"), ("person_name", "报销人员"), ("bank_card", "银行卡号")):
        if not invoice[key].strip():
            issues.append(label)
    return issues


def _source_label(name: str, page: int, part: int = 0) -> str:
    if not page:
        return name
    suffix = f" · 第 {part + 1} 张" if part else ""
    return f"{name}（第 {page} 页{suffix}）"


class InvoiceRowDelegate(QStyledItemDelegate):
    """Keep the ledger opaque and use color only in the status column."""

    def paint(self, painter, option, index):
        table = option.widget
        tab = getattr(table, "invoice_tab", None)
        row = index.row()
        col = index.column()
        if tab is not None and (invoice := tab._table_invoices.get(row)):
            status = invoice["status"]
        else:
            super().paint(painter, option, index)
            return
        pal = option.palette
        selected = bool(option.state & QStyle.State_Selected)
        bg = pal.color(QPalette.Highlight if selected else QPalette.AlternateBase if row % 2 else QPalette.Base)
        text = pal.color(QPalette.HighlightedText if selected else QPalette.Text)
        if col == 9 and not selected:
            dark = pal.color(QPalette.Window).lightness() < 128
            status_colors = {
                STATUS_PAID: ("#347451", "#9AD6AF"),
                STATUS_EXPORTED: ("#365E9C", "#A5C1FF"),
                STATUS_DUPLICATES: ("#6D516F", "#D1A8D8"),
            }
            text = QColor(status_colors.get(status, ("#835326", "#E1B991"))[dark])
        rect = option.rect
        painter.save()
        painter.fillRect(rect, bg)
        painter.setPen(pal.color(QPalette.Mid))
        painter.drawLine(rect.bottomLeft(), rect.bottomRight())
        opt = type(option)(option)
        opt.rect = rect.adjusted(6 if col else 2, 2, -6, -2)
        opt.backgroundBrush = QBrush(bg)
        opt.state &= ~QStyle.State_Selected
        pal = opt.palette
        pal.setColor(QPalette.Text, text)
        pal.setColor(QPalette.WindowText, text)
        pal.setColor(QPalette.ButtonText, text)
        pal.setColor(QPalette.Highlight, bg)
        pal.setColor(QPalette.HighlightedText, text)
        opt.palette = pal
        super().paint(painter, opt, index)
        painter.restore()


class ImportWorker(QThread):
    finished_batch = Signal(list)  # list[invoice_id]
    failed = Signal(str)
    progress = Signal(int, int, str)  # current, total, message
    review_requested = Signal(int, int)  # unique, repeated
    saving = Signal()

    def __init__(self, db, paths: list[str], *, archive=True, review_duplicates=False):
        super().__init__()
        self.db_path = db.db_path
        self.paths = paths
        self.archive = archive
        self.review_duplicates = review_duplicates
        self._cancelled = False
        self._committing = False
        self._state_lock = Lock()
        self._decision = Event()
        self.keep_duplicates = False
        self.duplicates: list[tuple[str, str, str, str]] = []
        self.issues: list[str] = []

    def cancel(self):
        with self._state_lock:
            if not self._committing:
                self._cancelled = True
        self._decision.set()

    @property
    def was_cancelled(self):
        return self._cancelled

    def choose_duplicates(self, keep: bool | None):
        if keep is None:
            self.cancel()
        else:
            self.keep_duplicates = keep
            self._decision.set()

    def run(self):
        # SQLite 连接不可跨线程复用：工作线程内自建连接
        from ..db import Database

        db = None
        candidates = []
        total = len(self.paths)
        try:
            db = Database(self.db_path)
            for i, p in enumerate(self.paths, 1):
                if self._cancelled:
                    break
                path = Path(p)
                self.progress.emit(i, total, f"正在识别：{path.name}")
                try:
                    check_input_size(path)
                    digest = file_hash(path)
                    results = ENGINE.extract_many(path, cancelled=lambda: self._cancelled)
                except Exception as exc:
                    self.issues.append(f"{path.name}：{error_text(exc, '无法读取发票，请检查文件是否损坏。')}")
                    continue
                if self._cancelled:
                    break
                single_source_invoice = len(results) == 1 and not results[0].issues
                for result in results:
                    fields = result.fields
                    label = _source_label(path.name, result.page, result.part)
                    for issue in result.issues:
                        self.issues.append(f"{label}：{issue}")
                    if result.skip_import:
                        continue
                    candidates.append((dict(
                        file_path=str(path.resolve()),
                        file_name=path.name,
                        source_page=result.page,
                        source_part=result.part,
                        source_hash=digest,
                        invoice_no=fields.invoice_no,
                        invoice_code=fields.invoice_code,
                        invoice_date=fields.invoice_date,
                        amount=fields.amount,
                        amount_raw=fields.amount_raw,
                        amount_needs_review=int(fields.amount is not None and not fields.total_confirmed),
                        seller=fields.seller,
                        project_name=fields.project_name,
                        item_spec=fields.item_spec,
                        quantity=fields.quantity,
                        unit=fields.unit,
                        unit_price=fields.unit_price,
                        lines=fields.lines,
                    ), single_source_invoice))
            preview_changed = False
            while True:
                preview = db.preview_import(candidates) if self.review_duplicates and not self._cancelled else None
                if not self._cancelled and (preview or preview_changed):
                    self._decision.clear()
                    if not self._cancelled:
                        count = len(preview or {})
                        self.review_requested.emit(len(candidates) - count, count)
                        self._decision.wait()
                with self._state_lock:
                    self._committing = not self._cancelled
                if not self._committing:
                    self.finished_batch.emit([])
                    return
                try:
                    ids, matches = db.commit_import(
                        candidates, keep_duplicates=self.keep_duplicates, preview=preview,
                    )
                    break
                except ImportPreviewChanged:
                    with self._state_lock:
                        self._committing = False
                    preview_changed = True
            self.saving.emit()
            inserted = set(ids)
            archived = set()
            for index, (fields, _) in enumerate(candidates):
                path, digest = Path(fields["file_path"]), fields["source_hash"]
                label = _source_label(fields["file_name"], fields["source_page"], fields["source_part"])
                if duplicate := matches.get(index):
                    reason = "本次已导入" if duplicate["id"] in inserted else "此前已导入"
                    self.duplicates.append((
                        label, fields["invoice_no"] or duplicate["invoice_no"], reason, duplicate["file_name"],
                    ))
                    if not self.keep_duplicates:
                        continue
                if self.archive and (path, digest) not in archived:
                    archived.add((path, digest))
                    try:
                        archive_copy(self.db_path.parent, path, digest)
                    except (OSError, ValueError) as exc:
                        self.issues.append(f"{path.name}：{error_text(exc, '原件未能归档。')}")
                if duplicate:
                    continue
                missing = [
                    name for name, value in (
                        ("发票号码", fields["invoice_no"]), ("金额", fields["amount"]),
                        ("开票方", fields["seller"]),
                    ) if value is None or value == ""
                ]
                if missing:
                    self.issues.append(f"{label}：{'、'.join(missing)}待核对（已保留）")
                elif fields["amount_needs_review"]:
                    self.issues.append(f"{label}：未确认价税合计，金额待核对")
                if fields["invoice_no"] and len(fields["invoice_no"]) != 20 and not fields["invoice_code"]:
                    self.issues.append(f"{label}：未识别到配套发票代码，仅按相同文件查重")
            self.finished_batch.emit(ids)
        except Exception as e:
            self.failed.emit(error_text(e, "导入未完成，请检查数据目录后重试。"))
        finally:
            if db is not None:
                db.close()


class ReparseWorker(QThread):
    """导出前逐张从原文件重新识别，刷新明细/项目名。"""

    finished_all = Signal(list)  # list[dict] invoices
    failed = Signal(str)
    cancelled = Signal()
    progress = Signal(int, int, str)

    def __init__(self, db, ids: list[int]):
        super().__init__()
        self.db_path = db.db_path
        self.ids = ids
        self._cancelled = False
        self.issues: list[str] = []

    @property
    def was_cancelled(self):
        return self._cancelled

    def cancel(self):
        self._cancelled = True

    def run(self):
        import json

        from ..db import Database

        db = None
        cached: dict[Path, list[ExtractedInvoice]] = {}
        total = len(self.ids)
        out = []
        try:
            db = Database(self.db_path)
            for i, iid in enumerate(self.ids, 1):
                if self._cancelled:
                    break
                inv = db.get_invoice(iid)
                if not inv:
                    continue
                fp = invoice_source(self.db_path.parent, inv)
                name = inv["file_name"] or inv["invoice_no"] or f"#{iid}"
                self.progress.emit(i, total, f"正在刷新识别：{name}")
                if self._cancelled:
                    break
                if fp:
                    try:
                        if fp not in cached:
                            cached[fp] = ENGINE.extract_many(fp, cancelled=lambda: self._cancelled)
                        if self._cancelled:
                            break
                        manual = set(json.loads(inv["manual_fields"]))
                        found = self._matching_invoice(inv, cached[fp], fp, manual)
                        if not found:
                            self.issues.append(f"{name}：原件无法与记录匹配，保留已保存的识别结果。")
                            out.append(inv)
                            continue
                        f = found.fields
                        updates = {
                            key: getattr(f, key)
                            for key in ("project_name", "item_spec", "quantity", "unit", "unit_price",
                                        "amount", "invoice_no", "invoice_code", "invoice_date", "seller")
                            if key not in manual and getattr(f, key) not in (None, "")
                            and (inv["status"] == STATUS_UNPAID or key not in ("invoice_no", "invoice_code"))
                        }
                        if "amount" in updates and (f.total_confirmed or inv["amount"] is None):
                            updates["amount_raw"] = f.amount_raw or inv["amount_raw"]
                            updates["amount_needs_review"] = int(not f.total_confirmed)
                        else:
                            updates.pop("amount", None)
                            if f.amount is not None and "amount" not in manual:
                                updates["amount_needs_review"] = 1
                        if f.lines:
                            updates["lines_json"] = json.dumps(f.lines, ensure_ascii=False)
                        if updates:
                            if "invoice_no" in updates or "invoice_code" in updates:
                                duplicate = db.find_invoice_duplicate(
                                    updates.get("invoice_no", inv["invoice_no"]),
                                    updates.get("invoice_code", inv["invoice_code"]), exclude=iid,
                                )
                                if duplicate:
                                    self.issues.append(f"{name}：刷新票号与另一条记录重复，未更新。")
                                    out.append(inv)
                                    continue
                            db.update_invoice(iid, **updates)
                            inv = db.get_invoice(iid) or inv
                    except Exception as exc:
                        self.issues.append(f"{name}：{error_text(exc, '无法刷新识别。')}")
                else:
                    self.issues.append(f"{name}：找不到原件，保留已保存的识别结果。")
                out.append(inv)
            out.sort(
                key=lambda x: (
                    x.get("batch_id") is None,
                    x.get("batch_id") or 0,
                    x.get("created_at") or "",
                    x.get("id") or 0,
                )
            )
            if self._cancelled:
                self.cancelled.emit()
            else:
                self.finished_all.emit(out)
        except Exception as e:
            self.failed.emit(error_text(e, "无法读取导出数据，请重试。"))
        finally:
            if db is not None:
                db.close()

    @staticmethod
    def _matching_invoice(inv, results, path, manual):
        results = [result for result in results if not result.skip_import]
        slot = next((r for r in results if r.page == inv["source_page"] and r.part == inv["source_part"]), None)
        number = inv["invoice_no"]

        def same_number(result):
            f = result.fields
            if not number or f.invoice_no != number:
                return False
            code = inv["invoice_code"]
            if len(number) == 20:
                return True
            if code and f.invoice_code:
                return code == f.invoice_code
            return bool(
                not inv["source_hash"] and inv["invoice_date"] and f.invoice_date == inv["invoice_date"]
                and inv["seller"] and f.seller == inv["seller"]
                and inv["amount"] is not None and f.amount == inv["amount"]
            )

        if slot and same_number(slot):
            return slot
        if slot and inv["source_hash"] and (
            not number or "invoice_no" in manual or not slot.fields.invoice_no
            or (number == slot.fields.invoice_no and len(number) != 20 and not slot.fields.invoice_code)
        ):
            if file_hash(path) == inv["source_hash"]:
                return slot
        matches = [r for r in results if same_number(r)]
        if len(matches) == 1:
            return matches[0]
        if (
            not number and not inv["source_hash"] and len(results) == 1
            and inv["amount"] is not None and results[0].fields.amount == inv["amount"]
            and inv["invoice_date"] and results[0].fields.invoice_date == inv["invoice_date"]
        ):
            return results[0]
        return None


class _InvoiceToolbar(QWidget):
    def __init__(self, stats, actions, parent):
        super().__init__(parent)
        self._stats = stats
        self._actions = actions
        self._stacked = None
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self._grid.setColumnStretch(1, 1)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._reflow()

    def minimumSizeHint(self):
        return QSize(max(self._stats.minimumSizeHint().width(), self._actions.minimumSizeHint().width()),
                     self._grid.minimumSize().height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._reflow()

    def event(self, event):
        if event.type() == QEvent.Type.LayoutRequest:
            self._reflow()
        return super().event(event)

    def _reflow(self):
        needed = self._stats.sizeHint().width() + self._actions.sizeHint().width()
        needed += 2 * self._grid.horizontalSpacing()
        stacked = self.width() < needed
        if self._stacked == stacked:
            return
        self._stacked = stacked
        self._grid.removeWidget(self._stats)
        self._grid.removeWidget(self._actions)
        left = Qt.AlignLeft | Qt.AlignVCenter
        if stacked:
            self._grid.addWidget(self._stats, 0, 0, 1, 3, left)
            self._grid.addWidget(self._actions, 1, 0, 1, 3, left)
        else:
            self._grid.addWidget(self._stats, 0, 0, left)
            self._grid.addWidget(self._actions, 0, 2, Qt.AlignRight | Qt.AlignVCenter)
        self.updateGeometry()


class InvoicesTab(QWidget):
    def __init__(self, db, config, parent=None):
        super().__init__(parent)
        self.db = db
        self.config = config
        self._worker: ImportWorker | None = None
        self._status = STATUS_UNPAID
        self._expanded_batches = set()
        self._table_invoices: dict[int, dict] = {}
        root = QVBoxLayout(self)

        # 状态与操作分成两组，窗口变窄时分行。
        stats_group = ToolbarGroup()
        stats = QHBoxLayout(stats_group)
        stats.setContentsMargins(4, 4, 4, 4)
        stats.setSpacing(2)
        self.lbl_total = QLabel("总发票张数：0")
        self.lbl_paid = QPushButton("已报销：0")
        self.lbl_exported = QPushButton("已导出：0")
        self.lbl_unpaid = QPushButton("未报销：0")
        self.lbl_duplicates = QPushButton("重复发票：0")
        self.status_pages = QButtonGroup(self)
        for status, button in (
            (STATUS_UNPAID, self.lbl_unpaid), (STATUS_EXPORTED, self.lbl_exported), (STATUS_PAID, self.lbl_paid),
            (STATUS_DUPLICATES, self.lbl_duplicates),
        ):
            button.setCheckable(True)
            self.status_pages.addButton(button)
            button.clicked.connect(lambda _checked, page=status: self._select_status(page))
        self.lbl_unpaid.setChecked(True)
        self.lbl_total.setContentsMargins(8, 0, 9, 0)
        for control in (self.lbl_total, self.lbl_unpaid, self.lbl_exported, self.lbl_paid, self.lbl_duplicates):
            font = control.font()
            font.setBold(True)
            control.setFont(font)
            if control is not self.lbl_total:
                control.setProperty("toolbarItem", True)
            stats.addWidget(control)
        actions_group = ToolbarGroup()
        actions = QHBoxLayout(actions_group)
        actions.setContentsMargins(4, 4, 4, 4)
        actions.setSpacing(2)
        btn_import = QPushButton("导入发票")
        btn_import.clicked.connect(self._import)
        btn_rebind = QPushButton("绑定／更换人员")
        btn_rebind.clicked.connect(self._rebind_checked)
        btn_batch = QPushButton("合并为报销批次")
        btn_batch.clicked.connect(self._merge_batch)
        btn_gen = QPushButton("生成报销单（勾选）")
        btn_gen.clicked.connect(self._generate_selected)
        btn_export = QPushButton("批量导出报销表")
        btn_export.clicked.connect(self._bulk_export)
        btn_del = QPushButton("删除勾选项")
        btn_del.clicked.connect(self._delete_checked)
        for button, role in (
            (btn_import, "primary"), (btn_rebind, "primary"), (btn_gen, "success"),
            (btn_export, "success"), (btn_del, "danger"),
        ):
            button.setProperty("actionRole", role)
        btn_import.setProperty("toolbarProminent", True)
        for b in (btn_import, btn_rebind, btn_batch, btn_gen, btn_export, btn_del):
            b.setProperty("toolbarItem", True)
            actions.addWidget(b)
        self._home_actions = (btn_import, btn_batch, btn_gen)
        self.btn_rebind = btn_rebind
        self.btn_export = btn_export
        root.addWidget(_InvoiceToolbar(stats_group, actions_group, self))

        # 筛选
        filt = QFormLayout()
        row1 = QHBoxLayout()
        self.ed_kw = QLineEdit()
        self.ed_kw.setPlaceholderText("姓名/工作室/发票号/开票方")
        self.ed_kw.setClearButtonEnabled(True)
        self.ed_kw.textChanged.connect(self.refresh)
        self.chk_review = QCheckBox("待核对")
        self.chk_review.toggled.connect(self.refresh)
        # 时间筛选：默认关闭；开启后默认近 30 天
        self.chk_date = QCheckBox("按时间筛选")
        self.chk_date.toggled.connect(self._on_date_toggled)
        today = QDate.currentDate()
        self._date_default_from = today.addDays(-30)
        self._date_default_to = today
        self.dt_from = QDateEdit(self._date_default_from)
        self.dt_from.setCalendarPopup(True)
        self.dt_from.setDisplayFormat("yyyy-MM-dd")
        self.dt_from.setDateRange(QDate(2000, 1, 1), QDate(2099, 12, 31))
        self.dt_to = QDateEdit(self._date_default_to)
        self.dt_to.setCalendarPopup(True)
        self.dt_to.setDisplayFormat("yyyy-MM-dd")
        self.dt_to.setDateRange(QDate(2000, 1, 1), QDate(2099, 12, 31))
        self.dt_from.setEnabled(False)
        self.dt_to.setEnabled(False)
        self.dt_from.dateChanged.connect(self.refresh)
        self.dt_to.dateChanged.connect(self.refresh)
        row1.addWidget(QLabel("关键字"))
        row1.addWidget(self.ed_kw)
        row1.addWidget(self.chk_review)
        row1.addWidget(self.chk_date)
        row1.addWidget(QLabel("导入起"))
        row1.addWidget(self.dt_from)
        row1.addWidget(QLabel("导入止"))
        row1.addWidget(self.dt_to)
        btn_reset = QPushButton("重置筛选")
        btn_reset.clicked.connect(self._reset_filter)
        row1.addWidget(btn_reset)
        row1.addStretch()
        filt.addRow(row1)
        root.addLayout(filt)

        self.table = QTableWidget(0, 11)
        self.table.setHorizontalHeaderLabels(
            [
                "选择", "姓名", "工作室", "开票日期", "竞赛栏目", "金额", "发票号码",
                "开票方", "导入时间", "报销状态", "批次",
            ]
        )
        hdr = self.table.horizontalHeader()
        # 窄列固定，宽列拉伸
        number_width = max(170, self.table.fontMetrics().horizontalAdvance("0" * 20) + 18)
        widths = {0: 40, 1: 72, 2: 56, 3: 104, 4: 76, 5: 76, 6: number_width, 9: 88, 10: 92}
        for col, w in widths.items():
            hdr.setSectionResizeMode(col, QHeaderView.Fixed)
            self.table.setColumnWidth(col, w)
        for col in (7, 8):
            hdr.setSectionResizeMode(col, QHeaderView.Stretch)
        self.table.horizontalHeaderItem(5).setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(29)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.cellDoubleClicked.connect(self._on_double)
        self.table.invoice_tab = self
        delegate = InvoiceRowDelegate(self.table)
        for col in range(0, 11):
            self.table.setItemDelegateForColumn(col, delegate)
        root.addWidget(self.table)
        ops = QHBoxLayout()
        self._batch_actions = []
        for text, slot in (
            ("全选", self._check_all),
            ("按批次全选", self._check_batches),
            ("清空勾选", self._uncheck_all),
        ):
            b = QPushButton(text)
            b.setProperty("toolbarItem", True)
            b.clicked.connect(slot)
            ops.addWidget(b)
            if slot == self._check_batches:
                self._batch_actions.append(b)
        batch_label = QLabel("选择批次")
        ops.addWidget(batch_label)
        self.combo_batch = QComboBox()
        self.combo_batch.setMinimumWidth(180)
        ops.addWidget(self.combo_batch)
        btn_check_batch = QPushButton("勾选该批次")
        btn_check_batch.setProperty("toolbarItem", True)
        btn_check_batch.clicked.connect(self._check_selected_batch)
        ops.addWidget(btn_check_batch)
        self._batch_actions.extend((batch_label, self.combo_batch, btn_check_batch))
        for text, slot in (
            ("打开原件", self._open_original),
            ("重新定位", self._relink_original),
            ("标记已报销", self._mark_paid),
            ("取回报销单", self._retrieve_reimbursement),
        ):
            button = QPushButton(text)
            button.setProperty("toolbarItem", True)
            button.clicked.connect(slot)
            ops.addWidget(button)
            if slot == self._mark_paid:
                button.setProperty("actionRole", "success")
                self.btn_mark_paid = button
            if slot == self._retrieve_reimbursement:
                self.btn_retrieve = button
            if slot == self._relink_original:
                self.btn_relink = button
        ops.addStretch()
        root.addLayout(ops)

        self.status_lbl = QLabel("")
        self.status_lbl.setForegroundRole(QPalette.PlaceholderText)
        root.addWidget(self.status_lbl)
        self._logo = install_logo_overlay(self)
        self._rows: list[dict] = []
        self._selection_update = QTimer(self)
        self._selection_update.setSingleShot(True)
        self._selection_update.timeout.connect(self._update_selection_summary)
        self.table.itemChanged.connect(self._schedule_selection_summary)
        self._progress = None
        self._reparse_worker = None
        self._select_status(STATUS_UNPAID)

    # ---------- 数据 ----------
    def _select_status(self, status):
        if self._status != status:
            self._status = status
            self._expanded_batches.clear()
        for button in self._home_actions:
            button.setVisible(status == STATUS_UNPAID)
        duplicates = status == STATUS_DUPLICATES
        self.btn_rebind.setText("分配给人员" if duplicates else "绑定／更换人员")
        for widget in (*self._batch_actions, self.btn_export, self.btn_relink, self.chk_review):
            widget.setVisible(not duplicates)
        self.btn_mark_paid.setVisible(status == STATUS_EXPORTED)
        self.btn_retrieve.setVisible(status in (STATUS_PAID, STATUS_EXPORTED))
        self.table.horizontalHeaderItem(9).setText("原票状态" if duplicates else "报销状态")
        self.table.horizontalHeaderItem(10).setText("重复件文件" if duplicates else "批次")
        self.refresh()

    def _history_key(self, inv):
        if self._status == STATUS_PAID:
            return inv["paid_at"], 0
        return inv["report_at"] or "", inv["report_id"] or 0

    def _toggle_history_batch(self, key):
        checked = set(self._checked_ids())
        if key in self._expanded_batches:
            self._expanded_batches.remove(key)
        else:
            self._expanded_batches.add(key)
        self.refresh(checked_ids=checked)

    def _history_groups(self, invoices):
        groups = {}
        for inv in invoices:
            groups.setdefault(self._history_key(inv), []).append(inv)
        return sorted(groups.items(), reverse=True)

    def _history_label(self, key):
        timestamp, report_id = key
        when = timestamp.split(".")[0] if timestamp else "时间未记录"
        label = "报销批次" if self._status == STATUS_PAID else "导出批次"
        suffix = f" · 第 {report_id} 批" if report_id else ""
        return f"{label} · {when}{suffix}"

    def _batch_key(self, invoice):
        return invoice["batch_id"] if self._status == STATUS_UNPAID else self._history_key(invoice)

    def refresh_if_changed(self):
        if self.db.change_token() != self._displayed_data:
            self.refresh(checked_ids=self._checked_ids())

    def refresh(self, *, checked_ids=()):
        self._displayed_data = self.db.change_token()
        date_from = ""
        date_to = ""
        if self.chk_date.isChecked():
            d0 = self.dt_from.date()
            d1 = self.dt_to.date()
            date_from = f"{d0.year():04d}-{d0.month():02d}-{d0.day():02d}"
            date_to = f"{d1.year():04d}-{d1.month():02d}-{d1.day():02d}"
        duplicates = self._status == STATUS_DUPLICATES
        if duplicates:
            keyword = self.ed_kw.text().strip().casefold()
            invoices = [
                dict(inv, status=STATUS_DUPLICATES)
                for inv in self.db.list_duplicate_imports()
                if (not date_from or date_from <= inv["created_at"][:10] <= date_to)
                and (not keyword or any(
                    keyword in (inv.get(key) or "").casefold()
                    for key in ("person_name", "studio", "invoice_no", "seller", "file_name")
                ))
            ]
        else:
            invoices = self.db.list_invoices(
                keyword=self.ed_kw.text(), status=self._status, date_from=date_from, date_to=date_to
            )
            if self.chk_review.isChecked():
                invoices = [inv for inv in invoices if self._review_issues(inv)]
        self.table.clearSpans()
        self.table.setRowCount(0)
        self._table_invoices.clear()
        display_rows = []
        if self._status in (STATUS_UNPAID, STATUS_DUPLICATES):
            display_rows.extend((None, inv) for inv in invoices)
        else:
            for key, group in self._history_groups(invoices):
                display_rows.append((key, len(group)))
                if key in self._expanded_batches:
                    display_rows.extend((None, inv) for inv in group)
        self._rows = []
        self.table.setRowCount(len(display_rows))
        for r, (key, inv) in enumerate(display_rows):
            self.table.setRowHeight(r, self.table.verticalHeader().defaultSectionSize())
            if key is not None:
                prefix = "收起" if key in self._expanded_batches else "展开"
                button = QPushButton(f"{prefix} {self._history_label(key)}（{inv} 张）")
                font = button.font()
                font.setBold(True)
                button.setFont(font)
                button.setProperty("glassAlignLeft", True)
                button.setToolTip(button.text())
                button.clicked.connect(lambda _checked, group_key=key: self._toggle_history_batch(group_key))
                self.table.setSpan(r, 0, 1, self.table.columnCount())
                self.table.setCellWidget(r, 0, button)
                button.ensurePolished()
                self.table.setRowHeight(r, max(self.table.rowHeight(r), button.sizeHint().height() + 6))
                continue
            self._table_invoices[r] = inv
            self._rows.append(inv)
            cb = QTableWidgetItem()
            cb.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            cb.setCheckState(Qt.Checked if inv["id"] in checked_ids else Qt.Unchecked)
            self.table.setItem(r, 0, cb)
            cat = inv.get("category_name") or ""
            status, batch = inv["status"], inv.get("batch_label") or ""
            if duplicates:
                status = inv["original_status"] or "已删除"
                batch = _source_label(inv["file_name"], inv["source_page"], inv["source_part"])
            elif self._status != STATUS_UNPAID:
                batch = self._history_label(self._history_key(inv)).partition(" · ")[2]
            vals = [
                inv.get("person_name") or "",
                inv.get("studio") or "",
                inv.get("invoice_date") or "",
                cat,
                inv.get("amount"),
                inv.get("invoice_no") or "",
                inv.get("seller") or "",
                inv.get("created_at") or "",
                status,
                batch,
            ]
            for c, v in enumerate(vals, 1):
                label = "" if v is None else f"{v:.2f}" if c == 5 else str(v)
                item = QTableWidgetItem(label)
                if c == 5:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.table.setItem(r, c, item)
            source_label = _source_label(
                inv["file_name"], inv["source_page"], inv["source_part"],
            )
            if duplicates:
                source_label += "\n原票：" + (inv["original_name"] or status)
            elif issues := self._review_issues(inv):
                source_label += "\n待核对：" + "、".join(issues)
            self.table.item(r, 0).setToolTip(source_label)
            for column in (3, 6, 7, 8, 10):
                item = self.table.item(r, column)
                item.setToolTip(item.text())
        if not duplicates:
            self._refresh_batch_combo()
        st = self.db.invoice_stats()
        self.lbl_total.setText(f"总发票张数：{st['total']}")
        self.lbl_paid.setText(f"已报销：{st['paid']}")
        self.lbl_exported.setText(f"已导出：{st['exported']}")
        self.lbl_unpaid.setText(f"未报销：{st['unpaid']}")
        count = self.db.duplicate_import_count()
        self.lbl_duplicates.setText(f"重复发票：{count}")
        self.lbl_duplicates.setVisible(duplicates or bool(count))
        self._update_selection_summary()

    def _schedule_selection_summary(self, item):
        if item.column() == 0 and not self._selection_update.isActive():
            self._selection_update.start(0)

    def _update_selection_summary(self):
        self._selection_update.stop()
        if self._rows:
            self.status_lbl.setText(f"当前显示 {len(self._rows)} 张  ·  已勾选 {len(self._checked_ids())} 张")
        elif self.table.rowCount():
            self.status_lbl.setText(f"{self.table.rowCount()} 个批次  ·  已勾选 0 张")
        elif self._status == STATUS_DUPLICATES:
            self.status_lbl.setText("没有符合条件的重复发票")
        else:
            self.status_lbl.setText("当前页面没有符合条件的发票")

    def _refresh_batch_combo(self):
        prev = self.combo_batch.currentData()
        self.combo_batch.blockSignals(True)
        self.combo_batch.clear()
        self.combo_batch.addItem("（选择已展开的批次）" if self._status != STATUS_UNPAID else "（选择导入批次）", None)
        seen = {}
        for inv in self._rows:
            bid = self._batch_key(inv)
            if bid and bid not in seen:
                seen[bid] = ((inv["batch_label"] or f"批次{bid}") if self._status == STATUS_UNPAID
                             else self._history_label(bid))
        for bid, label in sorted(seen.items(), reverse=True):
            self.combo_batch.addItem(label, repr(bid))
        idx = self.combo_batch.findData(prev)
        self.combo_batch.setCurrentIndex(idx if idx >= 0 else 0)
        self.combo_batch.blockSignals(False)

    def _on_date_toggled(self, checked: bool):
        self.dt_from.setEnabled(checked)
        self.dt_to.setEnabled(checked)
        self.refresh()

    def _reset_filter(self):
        self.ed_kw.clear()
        self.chk_review.setChecked(False)
        self.chk_date.setChecked(False)
        self.dt_from.setDate(self._date_default_from)
        self.dt_to.setDate(self._date_default_to)

    def _checked_ids(self) -> list[int]:
        ids = []
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 0)
            if it and it.checkState() == Qt.Checked:
                ids.append(self._table_invoices[r]["id"])
        return ids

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

    def _check_batches(self):
        """把当前勾选行所在的导入批次整批勾上。"""
        checked = set(self._checked_ids())
        if not checked:
            QMessageBox.information(self, "提示", "请先勾选至少一行，再按批次全选")
            return
        bids = {self._batch_key(inv) for inv in self._rows if inv["id"] in checked}
        bids.discard(None)
        if not bids:
            QMessageBox.information(self, "提示", "勾选的发票没有批次。请先合并为报销批次。")
            return
        for r, inv in self._table_invoices.items():
            if self._batch_key(inv) in bids:
                it = self.table.item(r, 0)
                if it:
                    it.setCheckState(Qt.Checked)

    def _check_selected_batch(self):
        """按批次下拉勾选整批。"""
        bid = self.combo_batch.currentData()
        if bid is None:
            QMessageBox.information(self, "提示", "请先在下拉框选择一个批次")
            return
        for r, inv in self._table_invoices.items():
            if repr(self._batch_key(inv)) == bid:
                it = self.table.item(r, 0)
                if it:
                    it.setCheckState(Qt.Checked)

    # ---------- 导入 ----------
    def _import(self):
        if self._worker and self._worker.isRunning():
            return
        paths, _ = QFileDialog.getOpenFileNames(self, "选择发票文件", "", FILE_EXTS)
        if not paths:
            return
        self.btn_state(False)
        self._progress = ProgressDialog("导入发票", len(paths), self)
        self._progress.canceled.connect(self._on_import_cancel)
        self._worker = ImportWorker(
            self.db, paths, archive=self.config.archive_originals, review_duplicates=True,
        )
        self._worker.progress.connect(self._progress.update_progress)
        self._worker.review_requested.connect(self._on_import_review)
        self._worker.saving.connect(self._on_import_saving)
        self._worker.finished_batch.connect(self._on_import_done)
        self._worker.failed.connect(self._on_import_fail)
        self._progress.show()
        self._worker.start()

    def _on_import_cancel(self):
        if self._worker is not None:
            self._worker.cancel()

    def _finish_import_progress(self):
        if self._progress:
            progress, self._progress = self._progress, None
            progress.canceled.disconnect(self._on_import_cancel)
            progress.finish()
            progress.deleteLater()

    def _on_import_review(self, unique: int, repeats: int):
        worker = self._worker
        if worker is not None and not worker.was_cancelled:
            choice = None
            try:
                choice = self._ask_import_duplicates(unique, repeats)
            finally:
                worker.choose_duplicates(choice)

    def _on_import_saving(self):
        if self._progress:
            self._progress.setCancelButton(None)
            self._progress.update_progress(self._progress.maximum(), message="正在保存发票…")

    def _ask_import_duplicates(self, unique: int, repeats: int) -> bool | None:
        dialog = QMessageBox(self)
        dialog.setIcon(QMessageBox.Question)
        dialog.setWindowTitle("发现重复发票" if repeats else "查重结果已变化")
        dialog.setText(f"本次识别出 {unique} 张未重复、{repeats} 张重复发票。")
        dialog.setInformativeText("全部导入时，重复件会单独放入「重复发票」，不参与报销。")
        keep = dialog.addButton("全部导入", QMessageBox.ActionRole)
        skip = dialog.addButton("仅导入未重复", QMessageBox.AcceptRole)
        cancel = dialog.addButton("取消导入", QMessageBox.RejectRole)
        dialog.setDefaultButton(skip)
        dialog.setEscapeButton(cancel)
        dialog.exec()
        return {keep: True, skip: False}.get(dialog.clickedButton())

    def btn_state(self, enabled: bool):
        for b in self.findChildren(QPushButton):
            b.setEnabled(enabled)

    def _on_import_fail(self, msg: str):
        self.btn_state(True)
        self._finish_import_progress()
        self.refresh()
        QMessageBox.warning(self, "导入失败", msg)

    def _on_import_done(self, ids: list):
        self.btn_state(True)
        self._finish_import_progress()
        self.refresh()
        worker = self._worker
        if worker and worker.was_cancelled:
            return
        if worker and (worker.duplicates or worker.issues):
            dialog = QMessageBox(self)
            dialog.setWindowTitle("导入结果")
            action = "待处理重复" if worker.keep_duplicates else "跳过重复"
            dialog.setText(
                f"新增 {len(ids)} 张，{action} {len(worker.duplicates)} 张，"
                f"异常或待核对 {len(worker.issues)} 项。"
            )
            dialog.setDetailedText("\n".join([
                f"{path}：{reason}，{number or '文件内容相同'}（已保留：{kept}）"
                for path, number, reason, kept in worker.duplicates
            ] + worker.issues))
            dialog.setStandardButtons(QMessageBox.Ok)
            dialog.exec()
        if ids:
            dlg = AssociateDialog(self, self.db, len(ids))
            if dlg.exec():
                self.db.associate_invoices(ids, **dlg.values())
        if worker and worker.keep_duplicates and worker.duplicates:
            self.lbl_duplicates.click()
        self.refresh()

    # ---------- 编辑 ----------
    def _rebind_checked(self):
        ids = set(self._checked_ids())
        if not ids:
            QMessageBox.information(self, "提示", "请先勾选要绑定或更换人员的发票")
            return
        rows = [r for r in self._rows if r["id"] in ids]
        if self._status == STATUS_DUPLICATES:
            self._assign_duplicates(ids, rows)
            return
        dialog = AssociateDialog(
            self, self.db, len(rows), rebind=True, current=rows[0] if len(rows) == 1 else None,
        )
        if not dialog.exec():
            return
        processed = sum(r["status"] != STATUS_UNPAID for r in rows)
        if processed and QMessageBox.question(
            self, "确认更换人员",
            f"所选发票中有 {processed} 张已导出或已报销。更换人员不会更改报销状态或原报销单。继续？",
        ) != QMessageBox.Yes:
            return
        self.db.associate_invoices(ids, **dialog.values())
        self.refresh()

    def _assign_duplicates(self, ids, rows):
        if any(row["original_status"] != STATUS_UNPAID for row in rows):
            QMessageBox.warning(self, "不能分配", "所选重复件的原票已导出、已报销或已删除。请只勾选原票未报销的重复件。")
            return
        dialog = AssociateDialog(self, self.db, len(rows), rebind=True, current=rows[0] if len(rows) == 1 else None)
        dialog.setWindowTitle("分配重复发票")
        if not dialog.exec():
            return
        if QMessageBox.question(
            self, "确认分配", "将更改原发票的人员归属，并移除所选重复件。不会新增待报销发票。继续？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        ) != QMessageBox.Yes:
            return
        try:
            self.db.assign_duplicate_imports(ids, **dialog.values())
        except ValueError as exc:
            QMessageBox.warning(self, "不能分配", error_text(exc, "无法分配所选重复件。"))
        self.refresh()

    def _on_double(self, row: int, col: int):
        if self._status == STATUS_DUPLICATES:
            return
        if not (inv := self._table_invoices.get(row)):
            return
        dlg = InvoiceEditDialog(self, inv)
        while dlg.exec():
            try:
                self.db.update_invoice_details(inv["id"], **dlg.values())
            except ValueError as exc:
                QMessageBox.warning(self, "无法保存", error_text(exc, "请检查输入内容后重试。"))
                continue
            self.refresh()
            break

    def _review_issues(self, inv: dict) -> list[str]:
        issues = _invoice_issues(inv)
        if not invoice_source(self.db.db_path.parent, inv):
            issues.append("缺少原件")
        if self.db.find_invoice_duplicate(inv["invoice_no"], inv["invoice_code"], exclude=inv["id"]):
            issues.append("票号重复")
        return issues

    def _selected_invoice(self):
        ids = self._checked_ids()
        if len(ids) == 1:
            if self._status == STATUS_DUPLICATES:
                return next((inv for inv in self._rows if inv["id"] == ids[0]), None)
            return self.db.get_invoice(ids[0])
        QMessageBox.information(self, "提示", "请勾选一张发票")
        return None

    def _open_original(self):
        if inv := self._selected_invoice():
            path = invoice_source(self.db.db_path.parent, inv)
            if not path:
                hint = "此重复件的原文件已移走或删除。" if self._status == STATUS_DUPLICATES else "请重新定位原件。"
                QMessageBox.warning(self, "原件不存在", hint)
            elif not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.resolve()))):
                QMessageBox.warning(self, "打开失败", "无法用系统默认程序打开原件。")

    def _relink_original(self):
        if self._status == STATUS_DUPLICATES:
            return
        inv = self._selected_invoice()
        if not inv:
            return
        filename, _ = QFileDialog.getOpenFileName(self, "重新定位发票原件", "", FILE_EXTS)
        if not filename:
            return
        try:
            path = Path(filename).resolve()
            digest = file_hash(path)
            result = None
            if digest != inv["source_hash"]:
                result = ReparseWorker._matching_invoice(
                    inv, ENGINE.extract_many(path), path, set(),
                )
                if not result:
                    raise ValueError("所选原件与记录中的发票不匹配。")
            updates = {"file_path": str(path), "file_name": path.name, "source_hash": digest}
            if result:
                updates.update(source_page=result.page, source_part=result.part)
            if self.config.archive_originals:
                archive_copy(self.db.db_path.parent, path, digest)
            self.db.update_invoice(inv["id"], **updates)
            self.refresh()
        except Exception as exc:
            QMessageBox.warning(self, "定位失败", error_text(exc, "无法读取或归档所选原件。"))

    def _mark_paid(self):
        rows = [self.db.get_invoice(iid) for iid in self._checked_ids()]
        if not rows or any(not row or row["status"] != STATUS_EXPORTED for row in rows):
            QMessageBox.information(self, "提示", "请选择已导出且实际完成报销的发票。")
            return
        if QMessageBox.question(
            self, "确认报销状态", f"确认 {len(rows)} 张发票均已完成报销？",
        ) == QMessageBox.Yes:
            self.db.mark_invoices_paid(row["id"] for row in rows)
            self.refresh()

    # ---------- 批次 / 导出 ----------
    def _merge_batch(self):
        ids = self._checked_ids()
        if len(ids) < 2:
            QMessageBox.information(self, "提示", "请至少勾选 2 张发票再合并批次")
            return
        self.db.create_batch(ids)
        self.refresh()
        QMessageBox.information(self, "完成", f"已将 {len(ids)} 张发票合并为一个报销批次")

    def _delete_checked(self):
        ids = self._checked_ids()
        if not ids:
            QMessageBox.information(self, "提示", "请先勾选要删除的发票")
            return
        if self._status == STATUS_DUPLICATES:
            if QMessageBox.question(
                self, "删除重复件", f"删除勾选的 {len(ids)} 个重复件？不会删除原发票或报销单。",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
            ) == QMessageBox.Yes:
                self.db.delete_duplicate_imports(ids)
                self.refresh()
            return
        processed = any(row["status"] != STATUS_UNPAID for iid in ids if (row := self.db.get_invoice(iid)))
        if (
            QMessageBox.question(
                self, "确认删除",
                f"将删除勾选的 {len(ids)} 条发票记录，原件归档仍保留。是否继续？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
            )
            != QMessageBox.Yes
        ):
            return
        if processed and QMessageBox.question(
            self, "再次确认删除",
            "其中有已导出或已报销的发票。删除后将不再显示，但会保留查重凭据和报销单副本。确认删除？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        ) != QMessageBox.Yes:
            return
        try:
            self.db.delete_invoices(ids, confirmed_processed=processed)
        except ValueError as exc:
            QMessageBox.warning(self, "不能删除", error_text(exc, "无法删除所选记录。"))
            return
        self.refresh()
        QMessageBox.information(self, "完成", f"已删除 {len(ids)} 张发票")

    def _invoices_sorted(self, ids: list[int]) -> list[dict]:
        """仅读库并排序，不做重新识别。"""
        out = [inv for iid in ids if (inv := self.db.get_invoice(iid))]
        out.sort(
            key=lambda x: (
                x.get("batch_id") is None,
                x.get("batch_id") or 0,
                x.get("created_at") or "",
                x.get("id") or 0,
            )
        )
        return out

    def _refresh_and_export(self, ids: list[int], title: str | None, batch_mode: bool):
        """后台刷新识别 → 导出 Excel；全程显示进度弹窗。"""
        self.btn_state(False)
        self._export_ids = ids
        self._export_title = title
        self._export_batch_mode = batch_mode
        self._progress = ProgressDialog("正在准备导出数据", len(ids), self)
        self._progress.canceled.connect(self._on_reparse_cancel)
        self._reparse_worker = ReparseWorker(self.db, ids)
        self._reparse_worker.progress.connect(self._progress.update_progress)
        self._reparse_worker.finished_all.connect(self._on_reparse_done)
        self._reparse_worker.cancelled.connect(self._on_reparse_cancelled)
        self._reparse_worker.failed.connect(self._on_reparse_fail)
        self._progress.show()
        self._reparse_worker.start()

    def _on_reparse_cancel(self):
        if getattr(self, "_reparse_worker", None):
            self._reparse_worker.cancel()

    def _on_reparse_cancelled(self):
        self.btn_state(True)
        if self._progress:
            self._progress.finish()

    def _on_reparse_fail(self, msg: str):
        self.btn_state(True)
        if getattr(self, "_progress", None):
            self._progress.finish()
        QMessageBox.warning(self, "导出失败", msg)

    def _on_reparse_done(self, invoices: list):
        if self._reparse_worker and self._reparse_worker.was_cancelled:
            self._on_reparse_cancelled()
            return
        self.btn_state(True)
        if getattr(self, "_progress", None):
            self._progress.finish()
        if not invoices:
            QMessageBox.information(self, "提示", "没有可导出的发票")
            return
        batch_mode = self._export_batch_mode
        title = self._export_title
        if batch_mode:
            blocked = []
            for inv in invoices:
                issues = _invoice_issues(inv)
                if inv["status"] != STATUS_UNPAID:
                    issues.append("已生成报销单或已报销")
                if self.db.find_invoice_duplicate(inv["invoice_no"], inv["invoice_code"], exclude=inv["id"]):
                    issues.append("票号重复")
                if issues:
                    label = inv["invoice_no"] or inv["file_name"] or f"#{inv['id']}"
                    blocked.append(f"{label}：{'、'.join(issues)}")
            if blocked:
                QMessageBox.warning(self, "报销单待核对", "\n".join(blocked[:12])
                                    + (f"\n另有 {len(blocked) - 12} 张" if len(blocked) > 12 else ""))
                return
        if self._reparse_worker and self._reparse_worker.issues:
            notice = QMessageBox(self)
            notice.setWindowTitle("原件或识别待核对")
            notice.setText("部分发票无法刷新识别。是否使用已保存的数据继续导出？")
            notice.setDetailedText("\n".join(self._reparse_worker.issues))
            notice.setStandardButtons(QMessageBox.Yes | QMessageBox.Cancel)
            notice.setDefaultButton(QMessageBox.Cancel)
            if notice.exec() != QMessageBox.Yes:
                return
        names = {i.get("person_name") for i in invoices}
        if batch_mode:
            default_title = title or (
                "报销单" if len(names) > 1 else f"{list(names)[0] or ''}报销单"
            )
            tdlg = TitleDialog(self, default_title)
            if not tdlg.exec():
                return
            title = tdlg.title() or default_title
            default_name = title + ".xlsx"
            kind = "保存报销单"
        else:
            default_name = "批量报销表.xlsx"
            kind = "批量导出报销表"
        path, _ = QFileDialog.getSaveFileName(
            self,
            kind,
            str(self.config.resolved_export_dir() / default_name),
            "电子表格 (*.xlsx)",
        )
        if not path:
            return
        try:
            dest = Path(path)
            template = self.config.resolved_template_path()
            if dest.suffix.lower() != ".xlsx" or dest.resolve() == template.resolve():
                raise ValueError("请另存为电子表格，不要覆盖报销模板。")
            if batch_mode:
                dest.parent.mkdir(parents=True, exist_ok=True)
                with TemporaryDirectory(dir=dest.parent) as tmp:
                    draft = Path(tmp) / "report.xlsx"
                    excel_io.export_reimbursement(invoices, draft, template_path=template, title=title, batch_mode=True)
                    self.db.record_reimbursement([inv["id"] for inv in invoices], draft, destination=dest)
            else:
                excel_io.export_reimbursement(invoices, dest, template_path=template, title=title, batch_mode=False)
        except Exception as e:
            QMessageBox.warning(self, "导出失败", error_text(e, "无法生成电子表格，请检查模板和保存位置。"))
            return
        if batch_mode:
            self.refresh()
            QMessageBox.information(
                self, "完成", f"已生成 {len(invoices)} 张发票的报销单：\n{path}"
            )
        else:
            self.refresh()
            QMessageBox.information(
                self, "完成", f"已导出勾选的 {len(invoices)} 张发票：\n{path}\n（批量导出不改变报销状态）"
            )

    def _generate_selected(self):
        if self._status == STATUS_DUPLICATES:
            return
        ids = self._checked_ids()
        if not ids:
            QMessageBox.information(self, "提示", "请先勾选发票（或使用批量导出）")
            return
        if any(row and row["status"] != STATUS_UNPAID for iid in ids if (row := self.db.get_invoice(iid))):
            QMessageBox.warning(
                self, "已有报销单", "所选发票包含已导出或已报销的记录。请只勾选未报销的发票，或使用「取回报销单」。",
            )
            return
        self._refresh_and_export(ids, title=None, batch_mode=True)

    def _retrieve_reimbursement(self):
        invoice = self._selected_invoice()
        if not invoice:
            return
        report = self.db.invoice_reimbursement(invoice["id"])
        if not report:
            QMessageBox.information(self, "没有副本", "这张票尚未生成报销单，或由旧版生成。旧版请使用原先保存的文件。")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "保存原报销单副本", str(self.config.resolved_export_dir() / report["file_name"]), "电子表格 (*.xlsx)",
        )
        if not path:
            return
        try:
            dest = Path(path)
            if dest.suffix.lower() != ".xlsx" or dest.resolve() == self.config.resolved_template_path().resolve():
                raise ValueError("请另存为电子表格，不要覆盖报销模板。")
            content = self.db.reimbursement_content(report["id"])
            if content is None:
                raise ValueError("找不到报销单副本。")
            dest.parent.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(dir=dest.parent) as tmp:
                draft = Path(tmp) / "report.xlsx"
                draft.write_bytes(content)
                draft.replace(dest)
            QMessageBox.information(self, "完成", f"已保存原报销单副本：\n{path}")
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "保存失败", error_text(exc, "无法保存报销单副本。"))

    def _bulk_export(self):
        if self._status == STATUS_DUPLICATES:
            return
        # 与「生成报销单」一致：只导出勾选的发票
        ids = self._checked_ids()
        if not ids:
            QMessageBox.information(self, "提示", "请先勾选要导出的发票（与「生成报销单」相同）")
            return
        self._refresh_and_export(ids, title=None, batch_mode=False)
