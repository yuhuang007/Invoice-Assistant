"""Excel 导入导出：人员模板、报销单与批量报销表。"""
from __future__ import annotations

import copy
import json
import re
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Iterable
from zipfile import BadZipFile, ZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from .invoice_files import check_input_size
from .paths import default_template_path

MAX_XLSX_EXPANDED_BYTES = 64 * 1024 * 1024
MAX_PERSON_ROWS = 20_000


def _checked_workbook(path: Path, **kwargs):
    check_input_size(path)
    try:
        with ZipFile(path) as archive:
            entries = archive.infolist()
            if len(entries) > 2048 or sum(entry.file_size for entry in entries) > MAX_XLSX_EXPANDED_BYTES:
                raise ValueError("电子表格解压体积过大，请拆分或重新保存后再打开。")
    except BadZipFile as exc:
        raise ValueError("不是有效的电子表格文件。") from exc
    return load_workbook(path, keep_links=False, **kwargs)


def _write_value(ws, row, column, value):
    cell = ws.cell(row=row, column=column, value=value)
    if isinstance(value, str):
        cell.data_type = "s"
    return cell


def _save_workbook(wb, dest: Path):
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=dest.parent) as directory:
            draft = Path(directory) / "workbook.xlsx"
            wb.save(draft)
            draft.replace(dest)
    finally:
        wb.close()

# ---------- 样式（对齐参考文件：宋体10、细边框、指定列宽） ----------
FONT = Font(name="宋体", size=10)
FONT_HEADER = Font(name="宋体", size=11, bold=True)
THIN = Side(style="thin")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
ALIGN_C = Alignment(horizontal="center", vertical="center", wrap_text=True)
ALIGN_L = Alignment(horizontal="left", vertical="center", wrap_text=True)

COL_WIDTHS = {
    "A": 9.88, "B": 6.5, "C": 10.25, "D": 30.75, "E": 23.89, "F": 21.63,
    "G": 6.5, "H": 8.91, "I": 11.63, "J": 12.45, "K": 16.89, "L": 9.22,
    "M": 9.22, "N": 38.78, "O": 16.89, "P": 37.0,
}
HEADERS = [
    "实验室名称", "序号", "日期", "项目", "发票编号", "品牌型号规格", "数量", "单位",
    "单价（元）", "金额（元）", "项目金额", "姓名", "个人金额",
    "浦发卡号（如果是其他卡号在后面备注）", "竞赛名称", "比赛项目",
]


def _to_serial(d: Any) -> int | None:
    if d is None or d == "":
        return None
    if isinstance(d, (int, float)):
        return int(d)
    if isinstance(d, datetime):
        d = d.date()
    if isinstance(d, date):
        return (d - date(1899, 12, 30)).days
    s = str(d).strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y年%m月%d日"):
        try:
            return (datetime.strptime(s, fmt).date() - date(1899, 12, 30)).days
        except ValueError:
            continue
    return None


FILL_NONE = PatternFill(fill_type=None)
FILL_YELLOW = PatternFill(start_color="FFFFFF00", end_color="FFFFFF00", fill_type="solid")


def _apply_cell(cell, *, header: bool = False, align=ALIGN_C, num_fmt: str | None = None, fill=None):
    cell.font = FONT_HEADER if header else FONT
    cell.border = BORDER
    cell.alignment = align
    cell.fill = fill if fill is not None else FILL_NONE
    if num_fmt:
        cell.number_format = num_fmt


def _style_row(ws, row: int, cols: int = 16):
    for c in range(1, cols + 1):
        _apply_cell(ws.cell(row=row, column=c))


def _set_widths(ws):
    for col, w in COL_WIDTHS.items():
        ws.column_dimensions[col].width = w


def _export_project_name(name: str) -> str:
    return re.sub(r"^\s*(?:[*＊][^*＊\r\n]+[*＊]\s*)+(?=\S)", "", name)


def _invoice_rows(inv: dict) -> list[dict]:
    """发票导出行。

    - 明细可解析且各行含税金额之和 ≈ 价税合计：一器件一行（数量/单价/金额按行）；
    - 否则整张一行：数量=1，单价=金额=价税合计。
    """
    amount = inv.get("amount")
    manual = set(json.loads(inv.get("manual_fields") or "[]"))
    lines = inv.get("lines") or inv.get("lines_json") or []
    if isinstance(lines, str):
        try:
            lines = json.loads(lines) if lines else []
        except ValueError:
            lines = []
    if lines and amount is not None:
        priced = [ln for ln in lines if ln.get("amount") is not None]
        amts = [float(ln["amount"]) for ln in priced]
        if amts and abs(sum(amts) - float(amount)) <= 0.1:
            rows = []
            # 明细金额按分项含税四舍五入，合计可能与价税合计差几分：末行补齐
            target = round(float(amount), 2)
            diff = round(target - sum(amts), 2)
            for idx, (ln, a) in enumerate(zip(priced, amts)):
                if idx == len(priced) - 1 and abs(diff) >= 0.01:
                    a = round(a + diff, 2)
                q = ln.get("qty") or 1
                try:
                    qf = float(q)
                except (TypeError, ValueError):
                    qf = 1.0
                # 单价统一按「金额 ÷ 数量」导出，保证 单价×数量=金额 自洽
                up = round(a / qf, 4) if qf else a
                name = ln.get("name") or inv.get("project_name") or ""
                spec = ln.get("spec") or ""
                if idx == 0:
                    if "project_name" in manual:
                        name = inv.get("project_name") or ""
                    if "item_spec" in manual:
                        spec = inv.get("item_spec") or ""
                rows.append(
                    {
                        "name": name,
                        "spec": spec,
                        "qty": q,
                        "unit": ln.get("unit") or "",
                        "unit_price": up,
                        "amount": a,
                    }
                )
            if rows:
                return rows
    return [
        {
            "name": inv.get("project_name") or "",
            "spec": inv.get("item_spec") or "",
            "qty": 1,
            "unit": inv.get("unit") or "",
            "unit_price": amount,
            "amount": amount,
        }
    ]


def _group_key(inv: dict) -> tuple:
    return (inv.get("studio") or "", inv.get("person_name") or "", inv.get("bank_card") or "")


def write_data_block(
    ws,
    start_row: int,
    invoices: list[dict],
    *,
    include_total: bool = True,
    seq_start: int = 1,
) -> int:
    """按参考样式写入数据区，返回数据区后下一空行（总金额行已写则为其后一行）。"""
    if not invoices:
        ws.cell(row=start_row, column=1, value="（无数据）")
        _style_row(ws, start_row)
        return start_row + 1

    row = start_row
    seq = seq_start
    person_blocks: list[tuple[int, int]] = []  # (m_cell_row_first, last) 个人金额块
    i = 0
    n = len(invoices)
    while i < n:
        inv = invoices[i]
        key = _group_key(inv)
        # 收集连续同人块
        j = i
        while j < n and _group_key(invoices[j]) == key:
            j += 1
        block_invoices = invoices[i:j]
        person_first_row = row
        seg_rows: list[tuple[int, int, str, str]] = []  # 每张发票 (首行, 末行, 栏目名, 备注)
        for invoice in block_invoices:
            lines = _invoice_rows(invoice)
            inv_first = row
            cat = invoice.get("category") or {}
            cat_name = invoice.get("category_name") or cat.get("name") or ""
            cat_note = invoice.get("category_note") or cat.get("note") or ""
            for li, line in enumerate(lines):
                amount = line.get("amount")
                unit_price = line.get("unit_price")
                qty = line.get("qty") if line.get("qty") not in (None, "") else 1
                try:
                    qty_val = float(qty)
                    if qty_val == int(qty_val):
                        qty_val = int(qty_val)
                except (TypeError, ValueError):
                    qty_val = qty
                vals = {
                    1: key[0] if li == 0 else None,
                    2: seq if li == 0 else None,
                    3: _to_serial(invoice.get("invoice_date")),
                    4: _export_project_name(line.get("name") or ""),
                    5: invoice.get("invoice_no") or "",
                    6: line.get("spec") or "",
                    7: qty_val,
                    8: line.get("unit") or "",
                    9: unit_price,
                    10: amount,
                    12: key[1] if li == 0 else None,
                    14: key[2] if li == 0 else None,
                    15: cat_name if li == 0 else None,
                    16: cat_note if li == 0 else None,
                }
                for col, v in vals.items():
                    cell = _write_value(ws, row, col, v)
                    _apply_cell(cell, align=ALIGN_L if col in (4, 6, 16) else ALIGN_C)
                # 日期列：按日期格式显示（值仍为 Excel 序列号）
                cdate = ws.cell(row=row, column=3)
                if isinstance(cdate.value, (int, float)):
                    cdate.number_format = "yyyy-mm-dd"
                for col in (9, 10):
                    c = ws.cell(row=row, column=col)
                    if isinstance(c.value, float):
                        c.number_format = "0.00######"
                row += 1
            inv_last = row - 1
            if inv_last > inv_first:
                ws.merge_cells(start_row=inv_first, start_column=2, end_row=inv_last, end_column=2)
                ws.merge_cells(start_row=inv_first, start_column=3, end_row=inv_last, end_column=3)
                ws.merge_cells(start_row=inv_first, start_column=5, end_row=inv_last, end_column=5)
            # 同一发票内相邻相同「项目」竖向合并居中
            r = inv_first
            while r <= inv_last:
                e = r
                name = ws.cell(row=r, column=4).value
                while e + 1 <= inv_last and ws.cell(row=e + 1, column=4).value == name:
                    e += 1
                if e > r:
                    ws.merge_cells(start_row=r, start_column=4, end_row=e, end_column=4)
                r = e + 1
            kcell = ws.cell(row=inv_first, column=11)
            if inv_last > inv_first:
                kcell.value = f"=SUM(J{inv_first}:J{inv_last})"
                ws.merge_cells(start_row=inv_first, start_column=11, end_row=inv_last, end_column=11)
            else:
                kcell.value = f"=J{inv_first}"
            _apply_cell(kcell)
            seg_rows.append((inv_first, inv_last, cat_name, cat_note))
            seq += 1
        person_last_row = row - 1
        # O/P：同人块内连续相同栏目合并（含单发票多明细行）
        s = 0
        while s < len(seg_rows):
            e = s
            while e + 1 < len(seg_rows) and seg_rows[e + 1][2] == seg_rows[s][2]:
                e += 1
            r1, _, cn, cnote = seg_rows[s]
            _, r2, _, _ = seg_rows[e]
            if r2 > r1:
                ws.merge_cells(start_row=r1, start_column=15, end_row=r2, end_column=15)
                ws.merge_cells(start_row=r1, start_column=16, end_row=r2, end_column=16)
            _write_value(ws, r1, 15, cn)
            _write_value(ws, r1, 16, cnote)
            for rr2 in range(r1, r2 + 1):
                _apply_cell(ws.cell(row=rr2, column=15))
                _apply_cell(ws.cell(row=rr2, column=16), align=ALIGN_L)
            s = e + 1
        # L/N/M：同人块内合并（卡号与姓名一样只显示一次）
        if person_last_row > person_first_row:
            ws.merge_cells(start_row=person_first_row, start_column=12, end_row=person_last_row, end_column=12)
            ws.merge_cells(start_row=person_first_row, start_column=13, end_row=person_last_row, end_column=13)
            ws.merge_cells(start_row=person_first_row, start_column=14, end_row=person_last_row, end_column=14)
        mcell = ws.cell(row=person_first_row, column=13)
        mcell.value = f"=SUM(K{person_first_row}:K{person_last_row})"
        _apply_cell(mcell)
        person_blocks.append((person_first_row, person_last_row, key[0]))
        i = j

    # A 列：相邻（含同块内）工作室相同的行区间合并
    s = 0
    while s < len(person_blocks):
        e = s
        studio = person_blocks[s][2]
        while e + 1 < len(person_blocks) and person_blocks[e + 1][2] == studio:
            e += 1
        r1 = person_blocks[s][0]
        r2 = person_blocks[e][1]
        if r2 > r1:
            ws.merge_cells(start_row=r1, start_column=1, end_row=r2, end_column=1)
        s = e + 1

    if include_total:
        trow = row
        _reset_row_styles(ws, trow, trow)
        ws.cell(row=trow, column=1, value="总金额")
        ws.cell(row=trow, column=11, value=f"=SUM(K{start_row}:K{row - 1})")
        ws.cell(row=trow, column=13, value=f"=SUM(M{start_row}:M{row - 1})")
        for c in range(1, 17):
            cell = ws.cell(row=trow, column=c)
            _apply_cell(cell, header=(c == 1), fill=FILL_YELLOW)
        return trow + 1
    return row


def _reset_row_styles(ws, first: int, last: int):
    """去掉模板残留的整行样式（否则 Excel 会把整行右侧空白也涂黄）。"""
    for r in range(first, last + 1):
        if r not in ws.row_dimensions:
            continue
        try:
            ws.row_dimensions[r].s = 0
        except Exception:
            pass
        try:
            ws.row_dimensions[r]._style = None
        except Exception:
            pass
        try:
            del ws.row_dimensions[r]
        except Exception:
            pass


def _clear_block(ws, first: int, last: int):
    """清除并取消合并 first..last 行（含底色，避免模板残留高亮）。"""
    to_unmerge = [
        str(r) for r in list(ws.merged_cells.ranges)
        if r.min_row >= first and r.max_row <= last
    ]
    for rng in to_unmerge:
        ws.unmerge_cells(rng)
    for row in ws.iter_rows(min_row=first, max_row=last, min_col=1, max_col=16):
        for cell in row:
            cell.value = None
            cell.fill = FILL_NONE
    _reset_row_styles(ws, first, last)


# ---------- 人员 ----------
PERSON_HEADERS = ["姓名", "学号", "浦发银行卡号", "所在工作室号"]
_PERSON_WIDTHS = (14, 16, 24, 16)


def person_template_path(dest: Path) -> Path:
    """人员导入模板：仅表头，不含任何示例数据（避免示例被误导入）。"""
    wb = Workbook()
    ws = wb.active
    ws.title = "人员"
    for i, h in enumerate(PERSON_HEADERS, 1):
        c = ws.cell(row=1, column=i, value=h)
        c.font = FONT_HEADER
        c.border = BORDER
        c.alignment = ALIGN_C
    for col, w in zip("ABCD", _PERSON_WIDTHS):
        ws.column_dimensions[col].width = w
    for col in "BC":
        ws.column_dimensions[col].number_format = "@"
        ws[f"{col}2"].number_format = "@"
    dest = Path(dest)
    _save_workbook(wb, dest)
    return dest


def export_persons(persons: list[dict], dest: Path) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "人员"
    for i, h in enumerate(PERSON_HEADERS, 1):
        c = ws.cell(row=1, column=i, value=h)
        c.font = FONT_HEADER
        c.border = BORDER
        c.alignment = ALIGN_C
    for r, p in enumerate(persons, 2):
        vals = [
            p.get("name", ""),
            p.get("student_no", ""),
            p.get("bank_card", ""),
            p.get("studio", ""),
        ]
        for i, v in enumerate(vals, 1):
            c = _write_value(ws, r, i, v)
            c.font = FONT
            c.border = BORDER
            c.alignment = ALIGN_C
    for col, w in zip("ABCD", _PERSON_WIDTHS):
        ws.column_dimensions[col].width = w
    dest = Path(dest)
    _save_workbook(wb, dest)
    return dest


def import_persons(src: Path) -> list[dict]:
    wb = _checked_workbook(Path(src), data_only=True, read_only=True)
    out = []
    invalid = []
    try:
        for line, (name, student_no, card, studio) in enumerate(
            wb.active.iter_rows(min_row=2, max_col=4, values_only=True), 2,
        ):
            if line > MAX_PERSON_ROWS + 1:
                raise ValueError(f"人员表最多支持 {MAX_PERSON_ROWS} 行，请拆分后导入。")
            name_s = str(name or "").strip()
            if not name_s or name_s == "姓名":
                continue
            for label, value in (("学号", student_no), ("银行卡号", card)):
                if (isinstance(value, (float, bool)) or
                    isinstance(value, int) and abs(value) >= 10**15):
                    invalid.append(f"第 {line} 行{label}")
            out.append({
                "name": name_s,
                "student_no": str(student_no).strip() if student_no is not None else "",
                "bank_card": str(card).strip() if card is not None else "",
                "studio": str(studio).strip() if studio is not None else "",
            })
    finally:
        wb.close()
    if invalid:
        raise ValueError("以下标识符可能已丢失精度："
                         + "、".join(invalid) + "。请从原始信息重新以文本填入，未导入任何人员。")
    return out


# ---------- 报销单 / 批量导出 ----------
def export_reimbursement(
    invoices: list[dict],
    dest: Path,
    *,
    template_path: Path,
    title: str | None = None,
    batch_mode: bool = False,
) -> Path:
    """生成单批次报销单或批量表，支持内置空白模板和自定义模板。"""
    dest = Path(dest)
    template_path = Path(template_path)
    if template_path == default_template_path() and not template_path.exists():
        wb = Workbook()
        ws = wb.active
        ws.title = "报销表"
        ws["A1"] = "报销表"
        if not batch_mode:
            for col, label in enumerate(HEADERS, 1):
                _apply_cell(ws.cell(2, col, label), header=True)
                _apply_cell(ws.cell(3, col), header=True)
            ws["A12"] = "请在下方填写报销明细"
    else:
        wb = _checked_workbook(template_path)
    ws = wb.active
    # 取消全部合并后重建需要的区域
    all_merges = [str(r) for r in list(ws.merged_cells.ranges)]
    for rng in all_merges:
        ws.unmerge_cells(rng)

    # 标题行 A1:P1 横向合并居中（否则被 A 列宽度截断）
    if title:
        _write_value(ws, 1, 1, title)
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=16)
    tcell = ws.cell(row=1, column=1)
    tcell.font = Font(name="宋体", size=14, bold=True)
    tcell.alignment = Alignment(horizontal="center", vertical="center")
    for c in range(1, 17):
        ws.cell(row=1, column=c).border = BORDER

    if batch_mode:
        _clear_block(ws, 4, max(20, ws.max_row))
        _set_widths(ws)
        # 重写表头样式（清除可能破坏的合并）
        for col in range(1, 17):
            c = ws.cell(row=2, column=col, value=HEADERS[col - 1])
            _apply_cell(c, header=True)
            c2 = ws.cell(row=3, column=col)
            _apply_cell(c2, header=True)
        # A2:A3 等竖向合并（与参考一致）
        for col in range(1, 17):
            if col != 1:  # A 列后续按数据块合并
                pass
        for col in (2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16):
            ws.merge_cells(start_row=2, start_column=col, end_row=3, end_column=col)
        ws.merge_cells(start_row=2, start_column=1, end_row=3, end_column=1)
        next_row = write_data_block(ws, 4, invoices)
        # 清理尾部残留示例行
        if next_row < ws.max_row:
            for r in range(next_row, ws.max_row + 1):
                for c in range(1, 17):
                    ws.cell(row=r, column=c).value = None
    else:
        # 保留标题/表头/示例/说明（1-12 行），重建 13-14 表头与数据区
        _clear_block(ws, 13, max(30, ws.max_row))
        # 说明行「以上为例子，从下方开始填」整行合并居中
        note = ws.cell(row=12, column=1).value
        if note:
            for c in range(2, 17):
                ws.cell(row=12, column=c).value = None
            ws.merge_cells(start_row=12, start_column=1, end_row=12, end_column=16)
            ncell = ws.cell(row=12, column=1)
            ncell.alignment = Alignment(horizontal="center", vertical="center")
            ncell.font = FONT
        # 第二表头
        for col in range(1, 17):
            c = ws.cell(row=13, column=col, value=HEADERS[col - 1])
            _apply_cell(c, header=True)
            c2 = ws.cell(row=14, column=col)
            _apply_cell(c2, header=True)
            ws.merge_cells(start_row=13, start_column=col, end_row=14, end_column=col)
        if title:
            _write_value(ws, 1, 1, title)
        _set_widths(ws)
        write_data_block(ws, 15, invoices)

    _save_workbook(wb, dest)
    return dest
