import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from openpyxl import load_workbook
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from app import excel_io
from app.config import Config
from app.db import Database, STATUS_EXPORTED, STATUS_PAID
from app.ocr_engine import OcrEngine
from app.ui.invoices_tab import InvoicesTab


class StudioWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = Database(self.root / "app.db")
        self.addCleanup(self.db.close)

    def test_export_writes_inputs_as_text_and_keeps_total_formula(self):
        literal = "=1+1"
        dest = self.root / "report.xlsx"
        excel_io.export_reimbursement(
            [{"person_name": literal, "bank_card": literal, "studio": literal,
              "invoice_no": literal, "project_name": literal, "item_spec": literal,
              "unit": literal, "amount": 1, "category_name": literal, "category_note": literal}],
            dest, title=literal, batch_mode=True, template_path=Config().resolved_template_path(),
        )
        workbook = load_workbook(dest)
        try:
            for address in ("A1", "A4", "D4", "E4", "F4", "H4", "L4", "N4", "O4", "P4"):
                self.assertEqual(workbook.active[address].data_type, "s", address)
                self.assertEqual(workbook.active[address].value, literal)
            self.assertEqual(workbook.active["K4"].value, "=J4")
        finally:
            workbook.close()
        excel_io.export_persons([dict.fromkeys(("name", "student_no", "bank_card", "studio"), literal)], dest)
        workbook = load_workbook(dest)
        try:
            self.assertTrue(all(cell.data_type == "s" for cell in workbook.active[2]))
        finally:
            workbook.close()

    def test_existing_reimbursement_cannot_start_new_generation(self):
        for status in (STATUS_EXPORTED, STATUS_PAID):
            with self.subTest(status=status):
                iid = self.db.add_invoice(status=status)
                tab = InvoicesTab(self.db, Config())
                with (
                    patch.object(tab, "_checked_ids", return_value=[iid]),
                    patch.object(tab, "_refresh_and_export") as refresh,
                    patch.object(QMessageBox, "warning"),
                ):
                    tab._generate_selected()
                refresh.assert_not_called()

    def test_completed_records_cannot_be_deleted_to_bypass_deduplication(self):
        iid = self.db.add_invoice(status=STATUS_PAID, invoice_no="12345678901234567890")
        draft = self.db.add_invoice()
        with self.assertRaises(ValueError):
            self.db.delete_invoices([iid, draft])
        self.assertIsNotNone(self.db.get_invoice(iid))
        self.assertIsNotNone(self.db.get_invoice(draft))

    def test_processed_pages_open_collapsed_and_do_not_share_selection(self):
        ids = {status: self.db.add_invoice(status=status)
               for status in ("未报销", STATUS_EXPORTED, STATUS_PAID)}
        tab = InvoicesTab(self.db, Config())
        self.assertEqual([row["id"] for row in tab._rows], [ids["未报销"]])
        tab._check_all()
        for status, button in ((STATUS_EXPORTED, tab.lbl_exported), (STATUS_PAID, tab.lbl_paid)):
            button.click()
            self.assertEqual(tab.table.rowCount(), 1)
            self.assertEqual(tab._checked_ids(), [])
            tab.table.cellWidget(0, 0).click()
            self.assertEqual([row["id"] for row in tab._rows], [ids[status]])
            tab.table.cellWidget(0, 0).click()
            self.assertEqual(tab.table.rowCount(), 1)
        tab.lbl_unpaid.click()
        self.assertEqual([row["id"] for row in tab._rows], [ids["未报销"]])

    def test_processed_deletion_needs_both_confirmations_and_keeps_duplicate_guard(self):
        for status, button_name in ((STATUS_PAID, "lbl_paid"), (STATUS_EXPORTED, "lbl_exported")):
            with self.subTest(status=status):
                number = str(12345678901234567890 + (status == STATUS_EXPORTED))
                iid = self.db.add_invoice(status=status, invoice_no=number)
                tab = InvoicesTab(self.db, Config())
                getattr(tab, button_name).click()
                tab.table.cellWidget(0, 0).click()
                tab._check_all()
                with patch.object(QMessageBox, "question", side_effect=[QMessageBox.Yes, QMessageBox.No]) as confirm:
                    tab._delete_checked()
                    self.assertEqual(confirm.call_count, 2)
                self.assertIsNotNone(self.db.get_invoice(iid))
                with (
                    patch.object(QMessageBox, "question", return_value=QMessageBox.Yes) as confirm,
                    patch.object(QMessageBox, "information"),
                ):
                    tab._delete_checked()
                    self.assertEqual(confirm.call_count, 2)
                self.assertIsNone(self.db.get_invoice(iid))
                self.assertEqual(self.db.list_invoices(status=status), [])
                self.assertIsNone(self.db.add_imported_invoice(invoice_no=number)[0])

    def test_chinese_setup_keeps_native_dialogs_enabled(self):
        from app.ui.chinese import install_chinese

        attribute = Qt.ApplicationAttribute.AA_DontUseNativeDialogs
        original = self.app.testAttribute(attribute)
        self.addCleanup(self.app.setAttribute, attribute, original)
        self.app.setAttribute(attribute, False)
        install_chinese(self.app)
        self.assertFalse(self.app.testAttribute(attribute))

    def test_standard_dialog_buttons_are_chinese(self):
        from app.ui.chinese import install_chinese

        install_chinese(self.app)
        box = QMessageBox()
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.Cancel)
        self.assertIn("是", box.button(QMessageBox.Yes).text())
        self.assertIn("取消", box.button(QMessageBox.Cancel).text())
        dialog = QFileDialog()
        dialog.setOption(QFileDialog.Option.DontUseNativeDialog)
        self.assertIn("文件", dialog.labelText(QFileDialog.FileName))
        self.assertEqual(dialog.labelText(QFileDialog.DialogLabel.LookIn), "查找位置：")
        self.assertEqual(dialog.labelText(QFileDialog.DialogLabel.FileType), "文件类型：")
        self.assertEqual(box.button(QMessageBox.Yes).text(), "是")

    def test_history_batch_headers_use_actual_export_and_payment_events(self):
        first, second, third = [self.db.add_invoice() for _ in range(3)]
        file = self.root / "report.xlsx"
        file.write_bytes(b"report")
        self.db.record_reimbursement([first, second], file)
        self.db.record_reimbursement([third], file)
        tab = InvoicesTab(self.db, Config())
        tab.lbl_exported.click()
        self.assertEqual(tab.table.rowCount(), 2)
        self.assertIn("（2 张）", tab.table.cellWidget(1, 0).text())
        self.db.mark_invoices_paid([first, third])
        tab.lbl_paid.click()
        self.assertEqual(tab.table.rowCount(), 1)
        self.assertIn("（2 张）", tab.table.cellWidget(0, 0).text())
        self.assertNotIn("时间未记录", tab.table.cellWidget(0, 0).text())

    def test_history_keeps_exact_original_bytes_and_updates_status(self):
        iid = self.db.add_invoice()
        source = self.root / "made.xlsx"
        source.write_bytes(b"test report bytes")
        self.db.record_reimbursement([iid], source)
        source.unlink()
        report = self.db.list_reimbursements()[0]
        self.assertEqual(report["file_name"], "made.xlsx")
        self.assertEqual(self.db.reimbursement_content(report["id"]), b"test report bytes")
        self.assertEqual(self.db.get_invoice(iid)["status"], STATUS_EXPORTED)
        with self.assertRaises(ValueError):
            self.db.record_reimbursement([iid], self.root / "replacement.xlsx")

    def test_archive_cleanup_leaves_shared_copy_until_last_reference_is_deleted(self):
        digest = "b" * 64
        originals = self.root / "originals"
        originals.mkdir()
        shared = originals / f"{digest}.pdf"
        shared.write_bytes(b"historical shared file")
        unrelated = originals / "notes.pdf"
        unrelated.touch()
        ids = [self.db.add_invoice(source_hash=digest, file_name="source.pdf", source_page=i) for i in (1, 2)]
        self.db.delete_invoices(ids[:1])
        self.assertEqual(self.db.unused_originals(), [])
        self.db.delete_invoices(ids[1:])
        self.assertEqual(self.db.cleanup_originals(self.db.unused_originals()), (1, []))
        self.assertFalse(shared.exists())
        self.assertTrue(unrelated.exists())

    def test_xlsx_package_limit_is_checked_before_parsing(self):
        file = self.root / "small.xlsx"
        with ZipFile(file, "w") as archive:
            archive.writestr("xl/workbook.xml", b"data for a small test")
        with patch.object(excel_io, "MAX_XLSX_EXPANDED_BYTES", 8, create=True):
            with self.assertRaisesRegex(ValueError, "解压"):
                excel_io.import_persons(file)

    def test_pdf_page_limit_is_checked_before_processing(self):
        import pypdfium2

        file = self.root / "sample.pdf"
        with pypdfium2.PdfDocument.new() as pdf:
            pdf.new_page(100, 100).close()
            pdf.save(file)
        with patch("app.ocr_engine.MAX_PDF_PAGES", 0, create=True):
            with self.assertRaisesRegex(ValueError, "页"):
                OcrEngine().extract_many(file)
