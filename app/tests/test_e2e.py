"""端到端：样例 PDF → 解析入库 → 关联 → 生成报销单/批量导出 → 校验。"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from openpyxl import load_workbook  # noqa: E402

from app.db import Database  # noqa: E402
from app.excel_io import export_reimbursement, export_persons, import_persons, person_template_path  # noqa: E402
from app.ocr_engine import OcrEngine  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "samples"
TEMPLATE = ROOT / "assets" / "发票模板.xlsx"


def test_e2e():
    td = Path(tempfile.mkdtemp())
    db = Database(td / "app.db")
    db.add_person("示例人员", "2023001", "0000000000000001", "L113")
    cid = db.add_category("智能汽车竞赛", "国赛")

    eng = OcrEngine()
    files = sorted(
        p for p in SAMPLES.glob("*.pdf")
        if "扫描" not in p.name and "合并" not in p.name
    )
    assert files, "缺少样例 PDF"
    ids = []
    for p in files:
        f, _ = eng.extract(p)
        assert f.amount is not None, f"{p.name} 金额未识别"
        assert f.invoice_no, f"{p.name} 号码未识别"
        iid = db.add_invoice(
            file_path=str(p), file_name=p.name,
            invoice_no=f.invoice_no, invoice_date=f.invoice_date,
            amount=f.amount, amount_raw=f.amount_raw, seller=f.seller,
            project_name=f.project_name, item_spec=f.item_spec,
            quantity=f.quantity, unit=f.unit, unit_price=f.unit_price,
            lines=f.lines, person_name="示例人员", bank_card="0000000000000001",
            studio="L113", category_id=cid,
        )
        ids.append(iid)
    st = db.invoice_stats()
    assert st["total"] == len(files) and st["unpaid"] == len(files)

    invoices = [db.get_invoice(i) for i in ids]
    invoices.sort(key=lambda x: x["created_at"])
    out1 = td / "批量报销表.xlsx"
    export_reimbursement(invoices, out1, template_path=TEMPLATE, batch_mode=False)
    ws = load_workbook(out1).active
    assert ws.cell(13, 1).value == "实验室名称"
    amounts = []
    r = 15
    while ws.cell(r, 2).value is not None or ws.cell(r, 10).value is not None:
        v = ws.cell(r, 10).value
        if isinstance(v, (int, float)):
            amounts.append(float(v))
        r += 1
        if r > 15 + len(files) * 5:
            break
    assert amounts, "导出金额为空"
    assert any(a < 0 for a in amounts) is False  # 本批样例均为正
    total = sum(a for a in amounts)
    assert abs(total - sum(i["amount"] for i in invoices)) < 0.01

    out2 = td / "报销单.xlsx"
    export_reimbursement(invoices, out2, template_path=TEMPLATE, title="示例报销单", batch_mode=True)
    ws2 = load_workbook(out2).active
    assert ws2.cell(1, 1).value == "示例报销单"
    assert ws2.cell(4, 1).value == "L113"

    db.mark_invoices_paid(ids)
    st2 = db.invoice_stats()
    assert st2["paid"] == len(files) and st2["unpaid"] == 0

    # 人员模板（应仅表头、无示例）/导入/导出
    pt = person_template_path(td / "人员模板.xlsx")
    rows = import_persons(pt)
    assert rows == [], "模板不应包含示例数据"
    from openpyxl import load_workbook as _lw
    ws_p = _lw(pt).active
    assert [ws_p.cell(1, i).value for i in range(1, 5)] == ["姓名", "学号", "浦发银行卡号", "所在工作室号"]
    assert ws_p.cell(2, 1).value is None
    export_persons(db.list_persons(), td / "人员表.xlsx")
    rows2 = import_persons(td / "人员表.xlsx")
    assert rows2 and rows2[0]["student_no"] == "2023001"
    db.close()
    print("e2e OK:", len(files), "invoices")


if __name__ == "__main__":
    test_e2e()
