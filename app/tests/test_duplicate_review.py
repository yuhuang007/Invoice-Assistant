import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QEventLoop, QPoint, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox, QPushButton

from app.config import Config
from app.db import Database, STATUS_UNPAID
from app.theme import STYLE_SHEET
from app.ui.invoices_tab import ImportWorker, InvoicesTab
from app.tests.test_invoice_workflow import MERGED, SINGLE


class DuplicateReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_import_choices_leave_no_writes_until_confirmed(self):
        copy = self.root / "copy.pdf"
        shutil.copyfile(MERGED, copy)
        for choice, expected in ((None, (1, 0)), (False, (9, 0)), (True, (9, 10))):
            with self.subTest(choice=choice):
                folder = self.root / str(choice)
                with self.open_db(folder / "app.db") as db:
                    ImportWorker(db, [str(SINGLE)], archive=False).run()
                    worker = ImportWorker(db, [str(MERGED), str(copy)], review_duplicates=True)
                    snapshots = []

                    def decide(added, repeats):
                        snapshots.append((added, repeats, db.invoice_stats()["total"],
                                          (folder / "originals").exists()))
                        worker.choose_duplicates(choice)

                    worker.review_requested.connect(decide)
                    worker.run()
                    self.assertEqual(snapshots, [(8, 10, 1, False)])
                    self.assertEqual((db.invoice_stats()["total"], len(db.list_duplicate_imports())), expected)
                    self.assertEqual((folder / "originals").exists(), choice is not None)
                    if choice:
                        self.assertEqual(len(db.list_invoices_for_export()), 9)
                        archived = next((folder / "originals").glob("*.pdf"))
                        self.assertNotIn(archived, db.unused_originals())

    def test_assignment_updates_only_unpaid_original_and_discard_preserves_it(self):
        with self.open_db(self.root / "app.db") as db:
            ImportWorker(db, [str(SINGLE)], archive=False).run()
            worker = ImportWorker(db, [str(SINGLE), str(SINGLE)], review_duplicates=True)
            worker.review_requested.connect(lambda *_: worker.choose_duplicates(True))
            worker.run()
            original = db.list_invoices(status=STATUS_UNPAID)[0]
            first, second = db.list_duplicate_imports()
            values = dict(person_name="测试人员", bank_card="123", studio="测试工作室")
            db.assign_duplicate_imports([first["id"]], **values)
            self.assertEqual(db.get_invoice(original["id"])["person_name"], values["person_name"])
            self.assertEqual(len(db.list_invoices_for_export()), 1)
            report = self.root / "report.xlsx"
            report.write_bytes(b"report")
            db.record_reimbursement([original["id"]], report)
            with self.assertRaisesRegex(ValueError, "已导出"):
                db.assign_duplicate_imports([second["id"]], **dict(values, person_name="另一人"))
            db.delete_duplicate_imports([second["id"]])
            self.assertEqual(db.list_duplicate_imports(), [])
            self.assertEqual(db.get_invoice(original["id"])["person_name"], values["person_name"])
            self.assertEqual(len(db.list_reimbursements()), 1)

    def test_picker_offers_three_chinese_choices_and_defaults_to_unique(self):
        with self.open_db(self.root / "app.db") as db:
            tab = InvoicesTab(db, Config())
            observed = []

            def inspect_prompt():
                dialog = self.app.activeModalWidget()
                if isinstance(dialog, QMessageBox):
                    observed.append(({b.text() for b in dialog.buttons()}, dialog.defaultButton().text()))
                    dialog.defaultButton().click()

            QTimer.singleShot(0, inspect_prompt)
            self.assertIs(tab._ask_import_duplicates(3, 2), False)
            self.assertEqual(observed, [
                ({"全部导入", "仅导入未重复", "取消导入"}, "仅导入未重复"),
            ])

    def test_old_duplicate_cannot_reassign_a_corrected_invoice_number(self):
        number = "20000000000000000001"
        with self.open_db(self.root / "app.db") as db:
            iid = db.add_invoice(invoice_no=number)
            db.commit_import([(dict(invoice_no=number), False)], keep_duplicates=True)
            db.update_invoice_details(iid, invoice_no="20000000000000000002")
            repeated = db.list_duplicate_imports()[0]
            with self.assertRaisesRegex(ValueError, "不再匹配"):
                db.assign_duplicate_imports([repeated["id"]], person_name="别人", bank_card="", studio="")
            self.assertEqual(db.get_invoice(iid)["person_name"], "")
            self.assertEqual(db.duplicate_import_count(), 1)

    def test_import_rechecks_choice_when_other_window_changes_records(self):
        with self.open_db(self.root / "app.db") as db:
            ImportWorker(db, [str(SINGLE)], archive=False).run()
            worker = ImportWorker(db, [str(SINGLE)], review_duplicates=True)
            choices = []

            def decide(added, repeats):
                choices.append((added, repeats))
                if repeats:
                    db.delete_invoices([db.list_invoices()[0]["id"]])
                    worker.choose_duplicates(False)
                else:
                    worker.choose_duplicates(None)

            worker.review_requested.connect(decide)
            worker.run()
            self.assertEqual(choices, [(0, 1), (1, 0)])
            self.assertEqual(db.invoice_stats()["total"], 0)

    def test_duplicate_page_is_separate_and_cannot_export_selected_copy(self):
        with self.open_db(self.root / "app.db") as db:
            ImportWorker(db, [str(SINGLE)], archive=False).run()
            worker = ImportWorker(db, [str(SINGLE)], review_duplicates=True)
            worker.review_requested.connect(lambda *_: worker.choose_duplicates(True))
            worker.run()
            tab = InvoicesTab(db, Config())
            self.assertEqual(len(tab._rows), 1)
            self.assertEqual(tab.lbl_duplicates.text(), "重复发票：1")
            tab.lbl_duplicates.click()
            self.assertEqual(len(tab._rows), 1)
            tab._check_all()
            with patch.object(QFileDialog, "getSaveFileName") as save:
                tab._bulk_export()
                save.assert_not_called()
            self.assertEqual(len(db.list_invoices_for_export()), 1)

    def test_import_button_keeps_duplicates_and_opens_review_page(self):
        with self.open_db(self.root / "app.db") as db:
            ImportWorker(db, [str(SINGLE)], archive=False).run()
            tab = InvoicesTab(db, Config(archive_originals=False))
            tab.show()
            prompts = []
            timer = QTimer()

            def answer_prompt():
                prompt = self.app.activeModalWidget()
                if isinstance(prompt, QMessageBox) and prompt.windowTitle() == "发现重复发票":
                    prompts.append(prompt.windowTitle())
                    next(button for button in prompt.buttons() if button.text() == "全部导入").click()
                elif isinstance(prompt, QMessageBox) and prompt.windowTitle() == "导入结果":
                    prompts.append(prompt.windowTitle())
                    prompt.accept()

            timer.timeout.connect(answer_prompt)
            timer.start(10)
            loop = QEventLoop()
            try:
                with patch.object(QFileDialog, "getOpenFileNames", return_value=([str(SINGLE)], "")):
                    tab._import()
                tab._worker.finished.connect(loop.quit)
                QTimer.singleShot(5000, loop.quit)
                loop.exec()
                self.assertFalse(tab._worker.isRunning())
                self.assertEqual(prompts, ["发现重复发票", "导入结果"])
                self.assertTrue(tab.lbl_duplicates.isChecked())
                self.assertEqual(len(tab._rows), 1)
                self.assertEqual(len(db.list_invoices()), 1)
            finally:
                timer.stop()
                if tab._worker.isRunning():
                    tab._worker.cancel()
                    tab._worker.wait()
                tab.close()

    def test_archived_file_is_kept_while_only_a_duplicate_uses_it(self):
        with self.open_db(self.root / "app.db") as db:
            ImportWorker(db, [str(SINGLE)], archive=False).run()
            worker = ImportWorker(db, [str(SINGLE)], review_duplicates=True)
            worker.review_requested.connect(lambda *_: worker.choose_duplicates(True))
            worker.run()
            original = db.list_invoices()[0]
            db.update_invoice(original["id"], file_path="", file_name="", source_hash="")
            archived = next((self.root / "originals").glob("*.pdf"))
            self.assertEqual(db.unused_originals(), [])
            db.delete_duplicate_imports([db.list_duplicate_imports()[0]["id"]])
            self.assertEqual(db.unused_originals(), [archived])

    def test_history_header_fits_its_button_with_large_font(self):
        with self.open_db(self.root / "app.db") as db:
            report = self.root / "report.xlsx"
            report.write_bytes(b"report")
            iid = db.add_invoice()
            db.record_reimbursement([iid], report)
            db.mark_invoices_paid([iid])
            tab = InvoicesTab(db, Config())
            tab.setStyleSheet(STYLE_SHEET)
            tab.setFont(QFont("Microsoft YaHei UI", 17))
            tab.resize(1350, 600)
            tab.show()
            tab.lbl_paid.click()
            self.app.processEvents()
            button = tab.table.cellWidget(0, 0)
            self.assertGreaterEqual(button.height(), button.sizeHint().height())
            self.assertEqual(tab.table.rowCount(), 1)
            button.click()
            self.assertEqual(tab.table.rowCount(), 2)
            tab.close()

    def test_header_uses_one_row_when_wide_and_wraps_actions_to_left(self):
        with self.open_db(self.root / "app.db") as db:
            tab = InvoicesTab(db, Config())
            self.addCleanup(tab.close)
            tab.setStyleSheet(STYLE_SHEET)
            tab.setFont(QFont("Microsoft YaHei UI", 10))
            tab.resize(1500, 600)
            tab.show()
            self.app.processEvents()
            import_button = next(b for b in tab.findChildren(QPushButton) if b.text() == "导入发票")

            def center(widget):
                return widget.mapTo(tab, widget.rect().center())

            def bounds(widget):
                return widget.rect().translated(widget.mapTo(tab, QPoint()))

            self.assertLessEqual(abs(center(tab.lbl_total).y() - center(import_button).y()), 1)
            self.assertLess(bounds(tab.lbl_paid).right(), bounds(import_button).left())

            tab.resize(980, 600)
            self.app.processEvents()
            self.assertGreater(bounds(import_button).top(), bounds(tab.lbl_total).bottom())
            self.assertEqual(bounds(import_button).left(), bounds(tab.lbl_total).left())
            self.assertLess(bounds(tab.btn_export).right(), tab.width())

            number = "20000000000000000001"
            db.commit_import([(dict(invoice_no=number), False)] * 2, keep_duplicates=True)
            tab.resize(1500, 600)
            tab.refresh()
            self.app.processEvents()
            self.assertTrue(tab.lbl_duplicates.isVisible())
            self.assertLessEqual(abs(center(tab.lbl_total).y() - center(import_button).y()), 1)
            self.assertLess(bounds(tab.lbl_duplicates).right(), bounds(import_button).left())

    @staticmethod
    def open_db(path):
        from contextlib import closing
        return closing(Database(path))
