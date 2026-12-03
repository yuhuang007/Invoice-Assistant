import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from openpyxl import load_workbook
from PySide6.QtWidgets import QApplication, QMessageBox

from app import config
from app.db import Database, STATUS_PAID
from app.excel_io import import_persons, person_template_path, _invoice_rows
from app.ocr_engine import OcrEngine
from app.ui.dialogs import InvoiceEditDialog, TitleDialog
from app.ui.invoices_tab import ImportWorker, InvoicesTab, ReparseWorker, _invoice_issues
from app.ui.settings_tab import SettingsTab

SAMPLES = Path(__file__).resolve().parents[2] / "samples"
SINGLE = next(SAMPLES.glob("*12.98*.pdf"))


class SafetyWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = Database(self.root / "data" / "app.db")
        self.addCleanup(self.db.close)

    def test_migration_refuses_existing_database_then_switches_on_restart(self):
        self.db.add_category("source")
        occupied = self.root / "occupied"
        old = Database(occupied / "app.db")
        old.add_category("existing")
        old.close()
        target = self.root / "new"
        cfg = config.Config()
        tab = SettingsTab(cfg, self.db)
        archive = self.db.db_path.parent / "originals"
        archive.mkdir()
        shutil.copyfile(SINGLE, archive / "original.pdf")
        with (
            patch.object(config.paths, "app_root", return_value=self.root),
            patch.object(config.paths, "default_data_dir", return_value=self.db.db_path.parent),
            patch("app.ui.settings_tab.QFileDialog.getExistingDirectory",
                  side_effect=[str(occupied), str(target)]),
            patch.object(QMessageBox, "question", return_value=QMessageBox.Yes),
            patch.object(QMessageBox, "warning") as warning,
            patch.object(QMessageBox, "information"),
        ):
            config.save_config(cfg)
            tab._migrate_data()
            self.assertTrue(warning.called)
            tab._migrate_data()
            self.assertEqual(config.load_config().resolved_data_dir(), target)
        self.assertEqual((target / "originals" / "original.pdf").read_bytes(), SINGLE.read_bytes())
        for folder, name in ((occupied, "existing"), (target, "source")):
            copied = Database(folder / "app.db")
            try:
                self.assertEqual([r["name"] for r in copied.list_categories()], [name])
            finally:
                copied.close()

    def test_invalid_amount_cannot_be_accepted(self):
        form = InvoiceEditDialog(data={"amount": 28.5})
        for invalid in ("28..50", "NaN", "12,34"):
            form.ed_amount.setText(invalid)
            with patch.object(QMessageBox, "warning") as warning:
                form.accept()
                self.assertFalse(form.result())
                self.assertTrue(warning.called)
        form.ed_amount.setText("-28.50")
        form.accept()
        self.assertEqual(form.values()["amount"], -28.5)

    def test_migration_config_failure_keeps_destination_retryable(self):
        target = self.root / "new"
        tab = SettingsTab(config.Config(), self.db)
        with (
            patch("app.ui.settings_tab.QFileDialog.getExistingDirectory", return_value=str(target)),
            patch.object(QMessageBox, "question", return_value=QMessageBox.Yes),
            patch.object(QMessageBox, "warning") as warning,
            patch("app.ui.settings_tab.save_config", side_effect=OSError("disk is read-only")),
        ):
            tab._migrate_data()
            self.assertTrue(warning.called)
        self.assertIsNone(next(target.iterdir(), None))
        self.assertEqual(tab.config.data_dir, "")

    def test_incomplete_reimbursement_does_not_open_save_dialog(self):
        iid = self.db.add_invoice(amount=28.50)
        tab = InvoicesTab(self.db, config.Config())
        tab._export_batch_mode = True
        tab._export_title = None
        with (
            patch.object(TitleDialog, "exec", return_value=1),
            patch.object(QMessageBox, "warning"),
            patch("app.ui.invoices_tab.QFileDialog.getSaveFileName", return_value=("", "")) as save,
        ):
            tab._on_reparse_done([self.db.get_invoice(iid)])
            save.assert_not_called()

    def test_cancelled_reparse_never_emits_partial_success(self):
        worker = ReparseWorker(self.db, [self.db.add_invoice(amount=12), self.db.add_invoice(amount=18)])
        output = []
        worker.finished_all.connect(output.append)
        worker.progress.connect(lambda *_: worker.cancel())
        worker.run()
        self.assertEqual(output, [])

    def test_person_template_and_import_protect_long_bank_numbers(self):
        path = person_template_path(self.root / "people.xlsx")
        book = load_workbook(path)
        self.assertEqual(book.active["B2"].number_format, "@")
        self.assertEqual(book.active["C2"].number_format, "@")
        book.active["A2"] = "Sample"
        book.active["C2"] = 1000000000000000007
        book.save(path)
        book.close()
        with self.assertRaisesRegex(ValueError, "2"):
            import_persons(path)

    def test_editing_cannot_duplicate_an_existing_number(self):
        number = "12345678901234567890"
        self.db.add_invoice(invoice_no=number)
        iid = self.db.add_invoice(amount=22)
        with self.assertRaises(ValueError):
            self.db.update_invoice_details(iid, invoice_no=number)
        self.assertEqual(self.db.get_invoice(iid)["invoice_no"], "")

    def test_identical_legacy_source_without_invoice_number_is_not_duplicated(self):
        from app.invoice_files import file_hash

        saved = self.db.add_invoice(file_path=str(SINGLE.resolve()))
        iid, duplicate = self.db.add_imported_invoice(
            single_source_invoice=True, source_hash=file_hash(SINGLE),
            invoice_no="12345678901234567890",
        )
        self.assertIsNone(iid)
        self.assertEqual(duplicate["id"], saved)

    def test_archived_copy_survives_original_removal(self):
        local = self.root / "incoming.pdf"
        shutil.copyfile(SINGLE, local)
        worker = ImportWorker(self.db, [str(local)])
        worker.run()
        row = self.db.list_invoices()[0]
        local.unlink()
        copies = list(self.db.db_path.parent.glob("originals/*.pdf"))
        self.assertEqual(len(copies), 1)
        self.assertEqual(copies[0].read_bytes(), SINGLE.read_bytes())
        self.db.update_invoice(row["id"], seller="")
        ReparseWorker(self.db, [row["id"]]).run()
        self.assertTrue(self.db.get_invoice(row["id"])["seller"])

    def test_unsupported_file_is_not_archived(self):
        path = self.root / "not-an-invoice.txt"
        shutil.copyfile(SINGLE, path)
        worker = ImportWorker(self.db, [str(path)])
        worker.run()
        self.assertTrue(worker.issues)
        self.assertFalse((self.db.db_path.parent / "originals").exists())

    def test_legacy_invoice_without_number_can_relink_matching_single_file(self):
        fields, _ = OcrEngine().extract(SINGLE)
        iid = self.db.add_invoice(amount=fields.amount, invoice_date=fields.invoice_date)
        tab = InvoicesTab(self.db, config.Config())
        tab._check_all()
        with (
            patch("app.ui.invoices_tab.QFileDialog.getOpenFileName", return_value=(str(SINGLE), "")),
            patch.object(QMessageBox, "warning"),
        ):
            tab._relink_original()
        self.assertEqual(Path(self.db.get_invoice(iid)["file_path"]), SINGLE.resolve())

    def test_export_rows_reconcile_even_with_missing_trailing_amount(self):
        invoice = {"amount": 100.05, "lines": [{"amount": 100}, {"amount": None}]}
        self.assertAlmostEqual(sum(r["amount"] for r in _invoice_rows(invoice)), 100.05)

    def test_export_and_payment_are_separate(self):
        iid = self.db.add_invoice(
            file_path=str(SINGLE.resolve()), invoice_no="12345678901234567890",
            invoice_date="2026-11-30", seller="测试开票方", project_name="配件",
            person_name="测试人员", bank_card="1234567890123456", amount=12.98,
        )
        tab = InvoicesTab(self.db, config.Config(default_export_dir=str(self.root)))
        tab._export_batch_mode = True
        tab._export_title = None
        with (
            patch.object(TitleDialog, "exec", return_value=1),
            patch("app.ui.invoices_tab.QFileDialog.getSaveFileName",
                  return_value=(str(self.root / "report.xlsx"), "")),
            patch.object(QMessageBox, "information"),
        ):
            tab._on_reparse_done([self.db.get_invoice(iid)])
        self.assertTrue((self.root / "report.xlsx").is_file())
        self.assertEqual(self.db.get_invoice(iid)["status"], "已导出")
        self.db.mark_invoices_paid([iid])
        self.assertEqual(self.db.get_invoice(iid)["status"], STATUS_PAID)
        self.db.mark_invoices_exported([iid])
        self.assertEqual(self.db.get_invoice(iid)["status"], STATUS_PAID)

    def test_manually_confirmed_total_clears_review_flag_without_changing_amount(self):
        iid = self.db.add_invoice(amount=12.98, amount_needs_review=1)
        initial = self.db.get_invoice(iid)
        self.assertIn("价税合计未核对", _invoice_issues(initial))
        dialog = InvoiceEditDialog(data=initial)
        dialog.chk_total_confirmed.setChecked(True)
        self.db.update_invoice_details(iid, **dialog.values())
        updated = self.db.get_invoice(iid)
        self.assertEqual(updated["amount"], 12.98)
        self.assertNotIn("价税合计未核对", _invoice_issues(updated))
