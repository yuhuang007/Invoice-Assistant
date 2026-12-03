import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from openpyxl import load_workbook
from PySide6.QtWidgets import QApplication, QMessageBox

from app.config import Config
from app.db import Database, STATUS_PAID
from app.excel_io import export_reimbursement
from app.ocr_engine import OcrEngine
from app.parse_invoice import merge_prefer_richer, parse_invoice_text, split_invoice_text
from app.ui.dialogs import AssociateDialog
from app.ui.invoices_tab import ImportWorker, InvoicesTab, ReparseWorker

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "samples"
MERGED = next(SAMPLES.glob("1-*.pdf"))
SINGLE = next(SAMPLES.glob("*12.98*.pdf"))
TEMPLATE = ROOT / "assets" / "发票模板.xlsx"


class InvoiceWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.db = Database(self.tmp / "test.db")
        self.addCleanup(self.db.close)

    def import_paths(self, *paths):
        worker = ImportWorker(self.db, list(map(str, paths)))
        errors = []
        worker.failed.connect(errors.append)
        worker.run()
        self.assertEqual(errors, [])
        return worker

    def test_combined_pdf_keeps_invoices_separate(self):
        self.import_paths(MERGED)
        rows = self.db.list_invoices_for_export()
        self.assertEqual(len(rows), 9)
        self.assertEqual(len({r["invoice_no"] for r in rows}), 9)
        self.assertAlmostEqual(sum(r["amount"] for r in rows), 796.30)
        self.assertEqual([r["source_page"] for r in rows], list(range(1, 10)))
        self.assertEqual(rows[0]["seller"], "示例第1号科技有限公司")
        self.assertEqual(rows[-1]["seller"], "示例第9号科技有限公司")

    def test_side_by_side_tax_numbers_are_not_party_names(self):
        f = parse_invoice_text(
            "电子发票（普通发票）\n开票日期：2026年11月24日\n"
            "购\n买\n方\n信\n息\n销\n售\n方\n信\n息\n"
            "名称： 名称：\n统一社会信用代码/纳税人识别号：\n"
            "李小明 四川测试电器有限公司\n"
            "00000000000000000X 00000000000000000Y\n"
            "项目名称 规格型号\n"
        )
        self.assertEqual((f.buyer, f.seller), ("李小明", "四川测试电器有限公司"))

    def test_renamed_copies_are_skipped_within_and_across_import_batches(self):
        copy = self.tmp / "renamed.pdf"
        shutil.copyfile(SINGLE, copy)
        self.import_paths(SINGLE, copy)
        self.assertEqual(self.db.invoice_stats()["total"], 1)
        self.import_paths(copy)
        self.assertEqual(self.db.invoice_stats()["total"], 1)

    def test_already_imported_invoice_is_skipped_inside_combined_pdf(self):
        f, _ = OcrEngine().extract(SINGLE)
        existing = self.db.add_invoice(invoice_no=f.invoice_no, amount=f.amount, status=STATUS_PAID)
        worker = self.import_paths(MERGED)
        rows = self.db.list_invoices_for_export()
        self.assertEqual(len(rows), 9)
        self.assertAlmostEqual(sum(r["amount"] for r in rows), 796.30)
        self.assertEqual(self.db.get_invoice(existing)["status"], STATUS_PAID)
        self.assertEqual([duplicate[2] for duplicate in worker.duplicates], ["此前已导入"])

    def test_import_summary_distinguishes_existing_and_in_batch_duplicates(self):
        copy = self.tmp / "renamed.pdf"
        shutil.copyfile(SINGLE, copy)
        first = self.import_paths(SINGLE, copy)
        second = self.import_paths(copy)
        self.assertEqual([row[2] for row in first.duplicates], ["本次已导入"])
        self.assertEqual([row[2] for row in second.duplicates], ["此前已导入"])

    def test_missing_number_only_uses_exact_file_and_location(self):
        a, duplicate = self.db.add_imported_invoice(source_hash="same", source_page=1)
        self.assertIsNone(duplicate)
        b, duplicate = self.db.add_imported_invoice(source_hash="same", source_page=1)
        self.assertIsNone(b)
        self.assertEqual(duplicate["id"], a)
        self.assertIsNotNone(self.db.add_imported_invoice(source_hash="same", source_page=2)[0])
        self.assertIsNotNone(self.db.add_imported_invoice(source_hash="other", source_page=1)[0])

    def test_short_numbers_with_different_invoice_codes_are_not_duplicates(self):
        a = self.db.add_imported_invoice(invoice_no="00001234", invoice_code="111111111111")[0]
        b = self.db.add_imported_invoice(invoice_no="00001234", invoice_code="222222222222")[0]
        duplicate = self.db.add_imported_invoice(invoice_no="００００ １２３４", invoice_code="222222222222")
        self.assertIsNotNone(a)
        self.assertIsNotNone(b)
        self.assertIsNone(duplicate[0])
        self.assertEqual(duplicate[1]["id"], b)

    def test_ocr_spaces_do_not_truncate_the_deduplication_key(self):
        f = parse_invoice_text("发票号码：2632200000 １２３４５６７８９０\n开票日期：2026年11月24日")
        self.assertEqual(f.invoice_no, "26322000001234567890")

    def test_short_number_alone_does_not_authorize_source_refresh(self):
        from app.ocr_engine import ExtractedInvoice

        iid = self.db.add_invoice(invoice_no="00001234", invoice_code="111111111111")
        original = self.db.get_invoice(iid)
        candidate = ExtractedInvoice(parse_invoice_text("发票号码：00001234\n价税合计（小写）¥50.00"), "")
        self.assertIsNone(ReparseWorker._matching_invoice(original, [candidate], SINGLE, set()))

    def test_reparse_uses_the_correct_page_of_combined_pdf(self):
        self.import_paths(MERGED)
        original = self.db.list_invoices_for_export()
        selected = original[1::3]
        output = []
        w = ReparseWorker(self.db, [row["id"] for row in selected])
        w.finished_all.connect(output.extend)
        w.run()
        self.assertEqual([row["invoice_no"] for row in output], [row["invoice_no"] for row in selected])
        self.assertEqual([row["amount"] for row in output], [40, 39, 128.52])

    def test_separate_invoice_headings_on_same_page(self):
        text = (
            "电子发票（普通发票）\n发票号码：12345678901234567890\n（小写）¥11.00\r\n"
            "电子发票（普通发票）\n发票号码：12345678901234567891\n（小写）¥22.00"
        )
        parts = [parse_invoice_text(part) for part in split_invoice_text(text)]
        self.assertEqual([f.invoice_no[-1:] for f in parts], ["0", "1"])
        self.assertEqual([f.amount for f in parts], [11, 22])

    def test_confirmed_total_beats_subtotal_on_continuation(self):
        partial = parse_invoice_text("合 计 ¥12.50")
        final = parse_invoice_text("价税合计（小写）¥40.00")
        self.assertEqual(merge_prefer_richer(partial, final).amount, 40.00)

    def test_export_strips_only_the_invoice_category_prefix(self):
        rows = [
            {"project_name": "*计算机配套产品*3D打印机线材", "amount": 71.30},
            {"project_name": "备用件 A*B", "amount": 1, "lines": [
                {"name": "＊电子元件＊电容", "qty": 1, "amount": 1},
            ]},
            {"project_name": "备用件 A*B", "amount": 1},
        ]
        for batch_mode, start in ((True, 4), (False, 15)):
            dest = self.tmp / f"export-{batch_mode}.xlsx"
            export_reimbursement(rows, dest, template_path=TEMPLATE, batch_mode=batch_mode)
            book = load_workbook(dest)
            try:
                self.assertEqual(
                    [book.active.cell(r, 4).value for r in range(start, start + 3)],
                    ["3D打印机线材", "电容", "备用件 A*B"],
                )
            finally:
                book.close()

    def test_rebind_selected_rows_preserves_category_and_paid_status(self):
        cid = self.db.add_category("测试栏目")
        iid = self.db.add_invoice(category_id=cid, status=STATUS_PAID)
        other = self.db.add_invoice(person_name="旧姓名")
        self.db.add_person("新姓名", "S001", "123456", "113")
        tab = InvoicesTab(self.db, Config())
        self.addCleanup(tab.deleteLater)
        tab._check_all()

        def select_person(dialog):
            dialog.combo_person.setCurrentIndex(1)
            return 1

        with patch.object(AssociateDialog, "exec", select_person), patch(
            "app.ui.invoices_tab.QMessageBox.question", return_value=QMessageBox.Yes,
        ):
            tab._rebind_checked()
            tab.lbl_paid.click()
            tab.table.cellWidget(0, 0).click()
            tab._check_all()
            tab._rebind_checked()
        for target in (iid, other):
            row = self.db.get_invoice(target)
            self.assertEqual((row["person_name"], row["bank_card"], row["studio"]),
                             ("新姓名", "123456", "113"))
        row = self.db.get_invoice(iid)
        self.assertEqual((row["category_id"], row["status"]), (cid, STATUS_PAID))

    def test_export_keeps_manual_seller_and_resolves_category(self):
        self.import_paths(SINGLE)
        iid = self.db.list_invoices()[0]["id"]
        cid = self.db.add_category("测试栏目", "备注")
        self.db.update_invoice(iid, category_id=cid)
        self.db.update_invoice_details(iid, seller="人工核对")
        output = []
        worker = ReparseWorker(self.db, [iid])
        worker.finished_all.connect(output.extend)
        worker.run()
        self.assertEqual(output[0]["seller"], "人工核对")
        self.assertEqual(output[0]["category_name"], "测试栏目")

if __name__ == "__main__":
    unittest.main()
