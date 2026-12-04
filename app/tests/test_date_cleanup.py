from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QCheckBox, QDialog, QMessageBox, QPushButton

from app.config import Config
from app.db import Database, STATUS_EXPORTED, STATUS_PAID
from app.tests.test_invoice_workflow import MERGED
from app.ui.invoices_tab import ImportWorker
from app.ui.main_window import MainWindow
from app.ui.settings_tab import SettingsTab


class DateCleanupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = Database(self.root / "app.db")
        self.addCleanup(self.db.close)
        self.day = date(2026, 12, 3)

    def test_inclusive_import_dates_and_reimport(self):
        before = self.db.add_invoice(created_at="2026-12-02 23:59:59")
        after = self.db.add_invoice(created_at="2026-12-04 00:00:00")
        pdf = self.root / "original.pdf"
        pdf.write_bytes(b"original")
        archive = self.root / "originals"
        archive.mkdir()
        archived = archive / ("a" * 64 + ".pdf")
        archived.write_bytes(b"archived")
        fields = dict(invoice_no="20000000000000000001", source_hash="a" * 64,
                      file_path=str(pdf), file_name=pdf.name)
        first = self.db.add_invoice(created_at="2026-12-03 00:00:00", invoice_date="2020-01-01", **fields)
        last = self.db.add_invoice(created_at="2026-12-03 23:59:59.999999")
        person = self.db.add_person("测试", "", "", "")
        category = self.db.add_category("测试栏目")
        plan = self.db.preview_invoice_cleanup(self.day, self.day)
        self.assertEqual({row[0] for row in plan.invoices}, {first, last})
        self.db.clear_invoice_records(plan)
        self.assertEqual({row["id"] for row in self.db.list_invoices()}, {before, after})
        iid, repeat = self.db.add_imported_invoice(**fields)
        self.assertIsNotNone(iid)
        self.assertIsNone(repeat)
        self.assertEqual(self.db.list_persons()[0]["id"], person)
        self.assertIsNotNone(self.db.get_category(category))
        self.assertTrue(pdf.is_file())
        self.assertTrue(archived.is_file())

    def test_processed_and_hidden_records_require_opt_in_and_keep_shared_report(self):
        selected = self.db.add_invoice(created_at="2026-12-03 12:00:00", invoice_no="20000000000000000002")
        outside = self.db.add_invoice(created_at="2026-12-02 23:59:59")
        paid = self.db.add_invoice(created_at="2026-12-03 12:00:00", status=STATUS_PAID)
        report = self.root / "already-exported.xlsx"
        report.write_bytes(b"report")
        self.db.record_reimbursement([selected, outside], report)
        report_id = self.db.invoice_reimbursement(outside)["id"]
        self.db.delete_invoices([selected], confirmed_processed=True)
        default = self.db.preview_invoice_cleanup(self.day, self.day)
        self.assertFalse(default.invoices)
        plan = self.db.preview_invoice_cleanup(self.day, self.day, statuses=(STATUS_EXPORTED, STATUS_PAID))
        self.assertEqual({row[0] for row in plan.invoices}, {selected, paid})
        self.db.clear_invoice_records(plan)
        self.assertIsNotNone(self.db.add_imported_invoice(invoice_no="20000000000000000002")[0])
        self.assertEqual(self.db.invoice_reimbursement(outside)["id"], report_id)
        self.assertEqual(self.db.reimbursement_content(report_id), b"report")
        self.assertEqual(report.read_bytes(), b"report")
        self.assertEqual(self.db.conn.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_exported_and_paid_can_be_cleared_independently(self):
        stamp = "2026-12-03 14:00:00"
        unpaid = self.db.add_invoice(created_at=stamp)
        for status in (STATUS_EXPORTED, STATUS_PAID):
            self.db.add_invoice(created_at=stamp, status=status, invoice_no="20000000000000000006")
        for status in (STATUS_EXPORTED, STATUS_PAID):
            preview = self.db.preview_invoice_cleanup(self.day, self.day, statuses=(status,), include_duplicates=False)
            self.assertEqual([row[1] for row in preview.invoices], [status])
            self.db.clear_invoice_records(preview)
            self.assertEqual(self.db.list_invoices(status=status), [])
        self.assertIsNone(self.db.find_invoice_duplicate("20000000000000000006"))
        self.assertIsNotNone(self.db.get_invoice(unpaid))

    def test_key_actions_have_consistent_roles_on_all_four_pages(self):
        win = MainWindow(self.db, Config())
        self.addCleanup(win.close)
        for page, labels in (
            (win.invoices_tab, {"导入发票": "primary", "生成报销单（勾选）": "success", "删除勾选项": "danger", "全选": None}),
            (win.persons_tab, {"新增": "primary", "批量导入": "primary", "导出人员表": "success", "删除勾选项": "danger"}),
            (win.categories_tab, {"新增": "primary", "删除勾选项": "danger", "全选": None}),
            (win.settings_tab, {"迁移数据目录…": "primary", "清空发票记录…": "danger"}),
        ):
            actual = {button.text(): button.property("actionRole") for button in page.findChildren(QPushButton)}
            self.assertEqual({name: actual[name] for name in labels}, labels)

    def test_only_duplicate_records_in_range_are_cleared(self):
        number = "20000000000000000003"
        self.db.add_invoice(invoice_no=number, created_at="2026-12-01 12:00:00")
        self.db.commit_import([(dict(invoice_no=number), False)] * 2, keep_duplicates=True)
        planned, outside = [r["id"] for r in self.db.list_duplicate_imports()]
        with self.db.conn:
            self.db.conn.executemany("UPDATE duplicate_imports SET created_at=? WHERE id=?", [
                ("2026-12-03 12:00:00", planned), ("2026-12-04 12:00:00", outside),
            ])
        plan = self.db.preview_invoice_cleanup(self.day, self.day)
        self.assertEqual(plan.duplicates, (planned,))
        self.db.clear_invoice_records(plan)
        self.assertEqual([r["id"] for r in self.db.list_duplicate_imports()], [outside])
        self.assertIsNotNone(self.db.find_invoice_duplicate(number))

    def test_same_combined_pdf_can_be_imported_again(self):
        def import_sample():
            worker = ImportWorker(self.db, [str(MERGED)])
            errors = []
            worker.failed.connect(errors.append)
            worker.run()
            self.assertEqual(errors, [])
            self.assertEqual(worker.duplicates, [])

        import_sample()
        original = self.db.list_invoices_for_export()
        self.assertEqual(len(original), 9)
        today = date.today()
        self.db.clear_invoice_records(self.db.preview_invoice_cleanup(today, today))
        self.assertEqual(self.db.list_invoices(), [])
        import_sample()
        self.assertEqual(
            [r["invoice_no"] for r in self.db.list_invoices_for_export()],
            [r["invoice_no"] for r in original],
        )

    def test_stale_preview_does_not_delete_changed_records(self):
        iid = self.db.add_invoice(created_at="2026-12-03 12:00:00")
        plan = self.db.preview_invoice_cleanup(self.day, self.day)
        self.db.add_invoice(created_at="2026-12-03 12:01:00")
        with self.assertRaisesRegex(ValueError, "重新"):
            self.db.clear_invoice_records(plan)
        self.assertIsNotNone(self.db.get_invoice(iid))
        with self.assertRaises(ValueError):
            self.db.preview_invoice_cleanup(self.day, date(2026, 12, 2))

    def test_cancel_final_confirmation_leaves_eligible_invoice(self):
        iid = self.db.add_invoice()
        tab = SettingsTab(Config(), self.db)
        self.addCleanup(tab.close)
        seen = []

        def respond():
            active = self.app.activeModalWidget()
            if isinstance(active, QMessageBox):
                seen.append(active.windowTitle())
                active.button(QMessageBox.No).click()
            elif isinstance(active, QDialog):
                seen.append(active.windowTitle())
                seen.append({item.text(): item.isChecked() for item in active.findChildren(QCheckBox)})
                active.accept()

        timer = QTimer()
        timer.timeout.connect(respond)
        timer.start(10)
        try:
            tab._clear_invoice_records()
        finally:
            timer.stop()
        self.assertEqual(seen, ["清空发票记录", {
            "未报销": True, "已导出": False, "已报销": False, "重复件": True,
        }, "确认清空发票记录"])
        self.assertIsNotNone(self.db.get_invoice(iid))
