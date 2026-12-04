import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from app.config import Config
from app.db import Database, STATUS_EXPORTED
from app.ui.invoices_tab import InvoicesTab
from app.ui.persons_tab import PersonsTab
from app.ui.progress import ProgressDialog


class WorkflowPolishTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.db = Database(self.root / "app.db")
        self.addCleanup(self.db.close)

    def test_opening_another_history_batch_preserves_visible_checks(self):
        first, second = [self.db.add_invoice() for _ in range(2)]
        report = self.root / "report.xlsx"
        report.write_bytes(b"fixture")
        self.db.record_reimbursement([first], report)
        self.db.record_reimbursement([second], report)
        tab = InvoicesTab(self.db, Config())
        self.addCleanup(tab.close)
        tab.lbl_exported.click()
        tab.table.cellWidget(0, 0).click()
        tab._check_all()
        before = tab._checked_ids()
        self.assertEqual(len(before), 1)
        tab.table.cellWidget(2, 0).click()
        self.assertEqual(tab._checked_ids(), before)
        tab.table.cellWidget(0, 0).click()
        self.assertEqual(tab._checked_ids(), [])
        self.assertEqual(len(self.db.list_invoices(status=STATUS_EXPORTED)), 2)

    def test_unbatched_invoice_does_not_select_other_unbatched_invoices(self):
        first = self.db.add_invoice()
        second = self.db.add_invoice()
        tab = InvoicesTab(self.db, Config())
        self.addCleanup(tab.close)
        from PySide6.QtCore import Qt

        tab.table.item(0, 0).setCheckState(Qt.Checked)
        with patch.object(QMessageBox, "information"):
            tab._check_batches()
        self.assertEqual(tab._checked_ids(), [second])
        self.assertNotIn(first, tab._checked_ids())

    def test_cancelled_person_import_does_not_write_remaining_rows(self):
        tab = PersonsTab(self.db, Config())
        self.addCleanup(tab.close)
        rows = [dict(name=f"测试{n}", student_no="", bank_card="", studio="") for n in range(3)]
        original_update = ProgressDialog.update_progress

        def update(dialog, current, total, message):
            original_update(dialog, current, total, message)
            if current == 2:
                dialog.cancel()

        with (
            patch.object(QFileDialog, "getOpenFileName", return_value=("fixture.xlsx", "")),
            patch("app.ui.persons_tab.excel_io.import_persons", return_value=rows),
            patch.object(ProgressDialog, "update_progress", new=update),
            patch.object(QMessageBox, "information") as result,
        ):
            tab._import()
        self.assertEqual([row["name"] for row in self.db.list_persons()], ["测试0"])
        self.assertIn("已取消", result.call_args.args[1])
