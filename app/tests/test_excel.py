import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from openpyxl import load_workbook  # noqa: E402

from app.excel_io import export_reimbursement  # noqa: E402

TEMPLATE = Path(__file__).resolve().parents[2] / "assets" / "发票模板.xlsx"

INV = [
    {
        "studio": "L113",
        "person_name": "示例人员",
        "bank_card": "0000000000000001",
        "invoice_no": "20000000000000000001",
        "invoice_date": "2026-08-05",
        "project_name": "*电子元件*电子元器件",
        "item_spec": "拨码一位 蓝色",
        "quantity": 2,
        "unit": "个",
        "unit_price": 2.455,
        "amount": 12.98,
        "category_name": "电子设计竞赛",
        "category_note": "省赛",
        "lines": [
            {"name": "*电子元件*电子元器件", "spec": "拨码一位", "qty": 2, "unit": "个", "unit_price": 2.455, "amount": 4.91},
            {"name": "*电子元件*电子元器件", "spec": "拨码4位", "qty": 2, "unit": "个", "unit_price": 2.485, "amount": 4.97},
            {"name": "*电子元件*电子元器件", "spec": "4p平拨", "qty": 1, "unit": "个", "unit_price": 3.1, "amount": 3.1},
        ],
    },
    {
        "studio": "L113",
        "person_name": "示例人员",
        "bank_card": "0000000000000001",
        "invoice_no": "20000000000000000002",
        "invoice_date": "2026-08-07",
        "project_name": "*计算机外部设备*800万",
        "item_spec": "4K摄像头",
        "quantity": 1,
        "unit": "个",
        "unit_price": 208,
        "amount": 208,
        "category_name": "智能汽车竞赛",
        "category_note": "国赛",
        "lines": [],
    },
    {
        "studio": "L110",
        "person_name": "李四",
        "bank_card": "0000000000000002",
        "invoice_no": "20000000000000000003",
        "invoice_date": "2026-08-25",
        "project_name": "*生产生活服务*其他生产",
        "item_spec": "",
        "quantity": 1,
        "unit": "",
        "unit_price": 123.52,
        "amount": -123.52,
        "category_name": "电子设计竞赛",
        "category_note": "省赛",
        "lines": [],
    },
]


def test_bulk_export(tmp_path=None):
    out = Path(tmp_path or ".") / "out_bulk.xlsx" if tmp_path else Path("out_bulk_test.xlsx")
    export_reimbursement(INV, out, template_path=TEMPLATE, title="24智能车室外赛", batch_mode=False)
    wb = load_workbook(out)
    ws = wb.active
    assert ws.cell(1, 1).value == "24智能车室外赛"
    assert ws.cell(13, 1).value == "实验室名称"
    # 多器件发票：一器件一行，行金额为含税，K=SUM 合并
    assert ws.cell(15, 1).value == "L113"
    assert ws.cell(15, 2).value == 1
    assert ws.cell(15, 7).value == 2
    assert ws.cell(15, 9).value == 2.455
    assert ws.cell(15, 10).value == 4.91
    assert ws.cell(16, 10).value == 4.97
    assert ws.cell(17, 10).value == 3.1
    assert ws.cell(15, 11).value == "=SUM(J15:J17)"
    assert ws.cell(15, 15).value == "电子设计竞赛"
    # 单器件发票：一行，数量=1，单价=金额=价税合计
    assert ws.cell(18, 2).value == 2
    assert ws.cell(18, 7).value == 1
    assert ws.cell(18, 10).value == 208
    assert ws.cell(18, 11).value == "=J18"
    assert ws.cell(18, 15).value == "智能汽车竞赛"
    assert ws.cell(19, 10).value == -123.52  # 负号保留
    assert ws.cell(20, 1).value == "总金额"
    merges = {str(r) for r in ws.merged_cells.ranges}
    assert "A15:A18" in merges  # 同工作室连续合并（含多行发票）
    assert "L15:L18" in merges  # 同人合并
    assert "M15:M18" in merges
    assert "E15:E17" in merges  # 同发票编号合并
    out.unlink(missing_ok=True)
    print("bulk export OK")


def test_batch_form():
    out = Path("out_batch_test.xlsx")
    export_reimbursement(INV[:2], out, template_path=TEMPLATE, title="示例报销单", batch_mode=True)
    wb = load_workbook(out)
    ws = wb.active
    assert ws.cell(1, 1).value == "示例报销单"
    assert ws.cell(4, 1).value == "L113"
    assert ws.cell(4, 10).value == 4.91
    assert ws.cell(7, 10).value == 208
    assert ws.cell(8, 1).value == "总金额"
    out.unlink(missing_ok=True)
    print("batch form OK")


if __name__ == "__main__":
    test_bulk_export()
    test_batch_form()
