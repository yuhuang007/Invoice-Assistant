from __future__ import annotations

import shutil
import sqlite3
from collections import Counter
from dataclasses import replace
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtCore import QDate, Qt
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .. import paths
from ..config import Config, save_config
from ..db import STATUS_UNPAID, STATUS_EXPORTED, STATUS_PAID
from .logo_footer import install_logo_overlay
from .chinese import error_text


def _rel(p: Path) -> str:
    """显示用：若在程序根目录下，展示相对路径（便于整包迁移后理解）。"""
    try:
        root = paths.app_root().resolve()
        rp = Path(p).resolve()
        if root in rp.parents or rp == root:
            return str(rp.relative_to(root))
    except Exception:
        pass
    return str(p)


def _path_label(text: str) -> QLabel:
    label = QLabel(text)
    label.setTextInteractionFlags(Qt.TextSelectableByMouse)
    label.setWordWrap(True)
    return label


def _settings_section(root, title: str) -> QFormLayout:
    heading = QLabel(title)
    font = heading.font()
    font.setBold(True)
    heading.setFont(font)
    root.addWidget(heading)
    line = QWidget()
    line.setFixedHeight(1)
    line.setBackgroundRole(QPalette.Mid)
    line.setAutoFillBackground(True)
    root.addWidget(line)
    form = QFormLayout()
    form.setHorizontalSpacing(18)
    form.setVerticalSpacing(8)
    root.addLayout(form)
    return form


class SettingsTab(QWidget):
    def __init__(self, config: Config, db, parent=None):
        super().__init__(parent)
        self.config = config
        self.db = db
        root = QVBoxLayout(self)
        form = _settings_section(root, "文件与目录")

        self.lbl_export = _path_label(_rel(config.resolved_export_dir()))
        b1 = QPushButton("选择默认导出目录")
        b1.clicked.connect(self._pick_export)
        row1 = QHBoxLayout()
        row1.addWidget(self.lbl_export, 1)
        row1.addWidget(b1)
        form.addRow("默认导出目录", row1)

        template = config.resolved_template_path()
        self.lbl_template = _path_label(_rel(template) if config.template_path or template.exists() else "内置空白模板")
        b2 = QPushButton("选择报销单模板…")
        b2.clicked.connect(self._pick_template)
        b2r = QPushButton("恢复默认模板")
        b2r.clicked.connect(self._reset_template)
        row2 = QHBoxLayout()
        row2.addWidget(self.lbl_template, 1)
        row2.addWidget(b2)
        row2.addWidget(b2r)
        form.addRow("报销单模板（可替换）", row2)

        self.lbl_data = _path_label(_rel(config.resolved_data_dir()))
        b3 = QPushButton("迁移数据目录…")
        b3.setProperty("actionRole", "primary")
        b3.clicked.connect(self._migrate_data)
        row3 = QHBoxLayout()
        row3.addWidget(self.lbl_data, 1)
        row3.addWidget(b3)
        form.addRow("数据目录", row3)

        root.addSpacing(8)
        form = _settings_section(root, "归档与记录")
        self.chk_archive = QCheckBox("归档新导入的发票原件")
        self.chk_archive.setChecked(config.archive_originals)
        self.chk_archive.toggled.connect(self._set_archive)
        archive_row = QHBoxLayout()
        archive_row.addWidget(self.chk_archive)
        cleanup = QPushButton("清理未使用的归档")
        cleanup.setProperty("actionRole", "danger")
        cleanup.clicked.connect(self._cleanup_originals)
        archive_row.addStretch()
        archive_row.addWidget(cleanup)
        form.addRow("原件归档", archive_row)

        clear_records = QPushButton("清空发票记录…")
        clear_records.setProperty("actionRole", "danger")
        clear_records.clicked.connect(self._clear_invoice_records)
        records_row = QHBoxLayout()
        records_row.addStretch()
        records_row.addWidget(clear_records)
        form.addRow("发票记录", records_row)

        about = QLabel(
            "发票整理器\n"
            "纯本地离线运行：无登录、无账号、无任何网络请求。\n"
            "所有数据仅保存在本地数据目录，可整目录拷贝迁移。\n"
            f"程序根目录：{_rel(paths.app_root())}"
        )
        about.setForegroundRole(QPalette.PlaceholderText)
        about.setContentsMargins(0, 16, 0, 0)
        root.addWidget(about)
        root.addStretch()
        copyright_lbl = QLabel(
            "此产品为光之国SJU-2023级-S503星球-编号051065的老登，于公元2026年9月12日产出"
        )
        copyright_lbl.setAlignment(Qt.AlignCenter)
        copyright_lbl.setForegroundRole(QPalette.PlaceholderText)
        copyright_lbl.setContentsMargins(8, 8, 8, 8)
        root.addWidget(copyright_lbl)
        self._logo = install_logo_overlay(self)

    def _pick_export(self):
        d = QFileDialog.getExistingDirectory(self, "选择默认导出目录", str(self.config.resolved_export_dir()))
        if d:
            self.config.default_export_dir = d
            save_config(self.config)
            self.lbl_export.setText(_rel(Path(d)))

    def _pick_template(self):
        p, _ = QFileDialog.getOpenFileName(
            self, "选择报销单模板", str(self.config.resolved_template_path()), "电子表格 (*.xlsx)"
        )
        if p:
            self.config.template_path = p
            save_config(self.config)
            self.lbl_template.setText(_rel(Path(p)))

    def _reset_template(self):
        self.config.template_path = ""
        save_config(self.config)
        template = self.config.resolved_template_path()
        self.lbl_template.setText(_rel(template) if template.exists() else "内置空白模板")

    def _migrate_data(self):
        target = QFileDialog.getExistingDirectory(self, "选择新的数据目录")
        if not target:
            return
        target_p = Path(target).resolve()
        source = self.db.db_path.parent.resolve()
        if target_p == source:
            return
        if target_p.is_relative_to(source) or source.is_relative_to(target_p):
            QMessageBox.warning(self, "迁移失败", "请选择与当前数据目录分开的空文件夹。")
            return
        if target_p.exists() and any(target_p.iterdir()):
            QMessageBox.warning(self, "迁移失败", "目标目录不是空文件夹，原有文件未改动。")
            return
        if QMessageBox.question(
            self, "确认", f"将数据迁移到：\n{target_p}\n迁移后请重启程序。继续？"
        ) != QMessageBox.Yes:
            return
        try:
            target_p.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(dir=target_p) as staging:
                stage = Path(staging)
                with closing(sqlite3.connect(stage / "app.db")) as backup:
                    self.db.conn.backup(backup)
                    if backup.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                        raise ValueError("目标数据库校验失败")
                originals = source / "originals"
                if originals.is_dir():
                    shutil.copytree(originals, stage / "originals")
                updated = replace(self.config, data_dir=str(target_p))
                published = []
                try:
                    for item in stage.iterdir():
                        dest = target_p / item.name
                        if dest.exists():
                            raise ValueError("目标目录已出现同名文件，未覆盖。")
                        item.rename(dest)
                        published.append(dest)
                    save_config(updated)
                except Exception:
                    for dest in reversed(published):
                        dest.rename(stage / dest.name)
                    raise
            self.config.data_dir = updated.data_dir
            self.lbl_data.setText(_rel(target_p))
            QMessageBox.information(self, "完成", "数据已复制并通过校验，旧目录仍保留。请重启程序。")
            QApplication.quit()
        except Exception as e:
            QMessageBox.warning(self, "迁移失败", error_text(e, "未能迁移数据，原目录保持不变。"))

    def _set_archive(self, checked: bool):
        try:
            save_config(replace(self.config, archive_originals=checked))
        except OSError as exc:
            self.chk_archive.blockSignals(True)
            self.chk_archive.setChecked(self.config.archive_originals)
            self.chk_archive.blockSignals(False)
            QMessageBox.warning(self, "设置未保存", error_text(exc, "无法写入设置。"))
        else:
            self.config.archive_originals = checked

    def _cleanup_originals(self):
        try:
            paths = self.db.unused_originals()
            if not paths:
                QMessageBox.information(self, "归档清理", "没有可清理的归档副本。")
                return
            if QMessageBox.question(
                self, "清理未使用的归档",
                f"删除 {len(paths)} 份没有被任何发票引用的归档副本？不会删除导入前的原文件。",
            ) != QMessageBox.Yes:
                return
            removed, failed = self.db.cleanup_originals(paths)
            if failed:
                QMessageBox.warning(self, "部分副本未删除", f"已清理 {removed} 份。\n" + "\n".join(failed[:8]))
            else:
                QMessageBox.information(self, "归档清理", f"已清理 {removed} 份归档副本。")
        except OSError as exc:
            QMessageBox.warning(self, "清理失败", error_text(exc, "无法清理归档副本。"))

    def _clear_invoice_records(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("清空发票记录")
        form = QFormLayout(dialog)
        today = QDate.currentDate()
        start, end = QDateEdit(today, dialog), QDateEdit(today, dialog)
        for field in (start, end):
            field.setCalendarPopup(True)
            field.setDisplayFormat("yyyy-MM-dd")
        form.addRow("导入起始日期", start)
        form.addRow("导入结束日期", end)
        choices = QHBoxLayout()
        statuses = {}
        for status in (STATUS_UNPAID, STATUS_EXPORTED, STATUS_PAID):
            check = QCheckBox(status, dialog)
            check.setChecked(status == STATUS_UNPAID)
            choices.addWidget(check)
            statuses[status] = check
        duplicates = QCheckBox("重复件", dialog)
        duplicates.setChecked(True)
        choices.addWidget(duplicates)
        form.addRow("清空类型", choices)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, dialog)
        buttons.button(QDialogButtonBox.Ok).setText("查看待清空数量")
        buttons.button(QDialogButtonBox.Ok).setProperty("actionRole", "primary")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        def update_preview_button():
            buttons.button(QDialogButtonBox.Ok).setEnabled(
                duplicates.isChecked() or any(check.isChecked() for check in statuses.values())
            )
        for check in (*statuses.values(), duplicates):
            check.toggled.connect(update_preview_button)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)

        while dialog.exec():
            try:
                preview = self.db.preview_invoice_cleanup(
                    start.date().toPython(), end.date().toPython(),
                    statuses=(status for status, check in statuses.items() if check.isChecked()),
                    include_duplicates=duplicates.isChecked(),
                )
            except (ValueError, sqlite3.Error) as exc:
                QMessageBox.warning(self, "无法预览", error_text(exc, "无法读取待清空记录，请稍后重试。"))
                continue
            if not (preview.invoices or preview.duplicates):
                QMessageBox.information(self, "没有可清空的记录", "所选范围内没有符合条件的发票记录。")
                continue
            counts = Counter(status for _, status, deleted in preview.invoices if not deleted)
            hidden = sum(bool(deleted) for _, _, deleted in preview.invoices)
            summary = [f"{status}：{counts[status]} 张" for status in preview.statuses]
            if preview.include_duplicates:
                summary.append(f"重复件：{len(preview.duplicates)} 份")
            if hidden:
                summary.append(f"已隐藏的查重记录：{hidden} 条")
            if QMessageBox.question(
                self, "确认清空发票记录",
                f"导入日期：{preview.start:%Y-%m-%d} 至 {preview.end:%Y-%m-%d}（含起止日）\n"
                + "\n".join(summary)
                + "\n\n将永久删除上述记录及其查重凭据，原件、归档和已导出的文件不受影响。继续？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
            ) != QMessageBox.Yes:
                return
            if any(status != STATUS_UNPAID or deleted for _, status, deleted in preview.invoices):
                if QMessageBox.question(
                    self, "再次确认清空",
                    "此次包含历史或隐藏记录。清空后，同一张票可重新导入；请确认不会让已报销的发票重复报销。继续？",
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
                ) != QMessageBox.Yes:
                    return
            try:
                self.db.clear_invoice_records(preview)
            except (ValueError, sqlite3.Error) as exc:
                QMessageBox.warning(self, "清空未完成", error_text(exc, "未能清空发票记录，数据未改动。"))
                continue
            QMessageBox.information(
                self, "清空完成", f"已清空 {len(preview.invoices)} 条发票记录和 {len(preview.duplicates)} 份重复件。",
            )
            return
