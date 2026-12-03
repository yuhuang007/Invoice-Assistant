"""离线 OCR 引擎：PDF 文本层优先，RapidOCR 兜底。"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
import math

from PIL import Image
from .invoice_files import check_input_size
from .ui.chinese import error_text

from .parse_invoice import (
    InvoiceFields,
    _clean_name,
    is_party_name,
    merge_prefer_richer,
    parse_amount,
    parse_invoice_text,
    split_invoice_text,
)

_IMG_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp"}
MAX_PDF_PAGES = 300
MAX_IMAGE_PIXELS = 24_000_000
MAX_IMAGE_EDGE = 8_000


@dataclass
class ExtractedInvoice:
    fields: InvoiceFields
    text: str
    page: int = 0  # 1-based; 0 for an image or a file without a readable page
    part: int = 0
    issues: list[str] = field(default_factory=list)
    skip_import: bool = False


def _boxes(text_page, *labels, rect=None):
    for label in labels:
        search = text_page.search(label)
        try:
            while match := search.get_next():
                start, count = match
                chars = [text_page.get_charbox(i) for i in range(start, start + count)]
                box = (
                    min(b[0] for b in chars), min(b[1] for b in chars),
                    max(b[2] for b in chars), max(b[3] for b in chars),
                )
                if rect is None or (
                    rect[0] <= box[0] < rect[2] and rect[1] <= box[1] < rect[3]
                ):
                    yield box
        finally:
            search.close()


def _pdf_parties(text_page, rect):
    labels = sorted(_boxes(text_page, "名称：", "名称:", rect=rect), key=lambda b: (-b[3], b[0]))
    for buyers in _boxes(text_page, "购买方信息", "购买方", rect=rect):
        for sellers in _boxes(text_page, "销售方信息", "销售方", rect=rect):
            roles = []
            for mark in (buyers, sellers):
                label = next((
                    b for b in labels
                    if 0 < b[0] - mark[0] <= 55 and mark[1] - 8 <= b[3] <= mark[3] + 10
                ), None)
                if label is None:
                    break
                roles.append((mark, label))
            if len(roles) != 2 or roles[0][1] == roles[1][1]:
                continue
            values = []
            for mark, label in roles:
                _, y0, x1, y1 = label
                right = min((other[0] for other, _ in roles if other[0] > mark[0]), default=rect[2])
                value = text_page.get_text_bounded(
                    x1 + 0.2, max(rect[1], y0 - max(9, y1 - y0)), right, min(rect[3], y1 + 4),
                )
                name = _clean_name(value.strip(" \r\n：:"))
                values.append(name if is_party_name(name) else "")
            if any(values):
                return tuple(values)
    return "", ""


def _join_project_lines(parts):
    name = parts[0]
    for piece in parts[1:]:
        if (name[-1].isascii() and piece[0].isascii() and name[-1].isalpha() and piece[0].isalpha()
                or re.match(r"[\u4e00-\u9fff]{2,}\d", piece)):
            name += " "
        name += piece
    return re.sub(r"^([*＊])([^*＊]+)([*＊])",
                  lambda m: m[1] + re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", m[2]) + m[3],
                  name)


_DETAIL_NUMBER = r"[-−–—]?\d+(?:\.\d+)?"
_DETAIL_VALUES = re.compile(
    rf"(?:(?P<unit>[^\d\s¥￥]+)\s+)?"
    rf"(?:(?P<qty>{_DETAIL_NUMBER})\s+(?P<price>{_DETAIL_NUMBER})\s+)?"
    rf"(?P<base>{_DETAIL_NUMBER})\s+\d{{1,3}}\s*[%％]\s+(?P<tax>{_DETAIL_NUMBER})"
)


def _pdf_detail_rows(text_page, rect):
    """Read one invoice's rows from geometric columns before interpreting values."""
    project = next(_boxes(text_page, "项目名称", rect=rect), None)
    spec = next(_boxes(text_page, "规格型号", rect=rect), None)
    unit = next(_boxes(text_page, "单 位", "单位", rect=rect), None)
    if not project or not spec or not unit:
        return []
    if max(project[3], spec[3], unit[3]) - min(project[3], spec[3], unit[3]) > 8:
        return []
    left, _, right, _ = rect
    name_right, spec_right = spec[0] - 2.5, unit[0] - 4
    if not project[2] < name_right < spec_right < right:
        return []
    top = project[1] - 0.5
    totals = _boxes(text_page, "合 计", "价税合计", rect=rect)
    bottom = max((b[3] for b in totals if b[3] < top), default=rect[1]) + 0.5
    marks = [b for b in _boxes(text_page, "*", "＊", rect=rect)
             if b[0] < name_right and bottom < b[1] < top]
    if not marks:
        return []
    start_x = min(b[0] for b in marks)
    starts = sorted((b[3] for b in marks if b[0] <= start_x + 3), reverse=True)
    edges = [top, *(y + 3.2 for y in starts[1:]), bottom]

    def cell(x0, x1, lo, hi):
        return [line.strip() for line in text_page.get_text_bounded(x0, lo, x1, hi).splitlines()
                if line.strip()]

    rows = []
    for hi, lo in zip(edges, edges[1:]):
        names = cell(left, name_right, lo, hi)
        values = cell(spec_right, right, lo, hi)
        matches = [m for line in values if (m := _DETAIL_VALUES.fullmatch(line))]
        if not names or not re.match(r"^[*＊][^*＊]+[*＊].+", names[0]) or len(matches) != 1:
            return []
        match = matches[0]
        name = _join_project_lines(names)
        spec_parts = cell(name_right, spec_right, lo, hi)
        if spec_parts and "-" in spec_parts[0] and re.match(r"[A-Za-z0-9-]", spec_parts[0]):
            spec_text = "".join(spec_parts)
        else:
            spec_text = " ".join(spec_parts)
            spec_text = re.sub(r"(?<=[\u4e00-\u9fff]) (?=[\u4e00-\u9fff](?: |$))", "", spec_text)
        base = parse_amount(match["base"])
        tax = parse_amount(match["tax"])
        amount = round(base + tax, 2)
        if rows and name == rows[-1]["name"] and not match["qty"] and amount < 0:
            previous = rows[-1]
            previous["amount"] = round(previous["amount"] + amount, 2)
            quantity = float(previous["qty"])
            previous["unit_price"] = round(previous["amount"] / quantity, 4) if quantity else None
            continue
        qty = match["qty"] or "1"
        rows.append({
            "name": name, "spec": spec_text, "qty": qty, "unit": match["unit"] or "",
            "unit_price": round(amount / float(qty), 4) if float(qty) else None, "amount": amount,
        })
    return rows


def _pdf_regions(text_page, rect):
    """Resolve stacked or side-by-side text invoices from their title positions."""
    titles = sorted(
        _boxes(text_page, "电子发票（", "电子发票(", "增值税普通发票", "增值税专用发票", rect=rect),
        key=lambda box: -box[3],
    )
    rows = []
    for title in titles:
        if rows and abs(title[3] - rows[-1][0][3]) <= 12:
            if all(abs(title[0] - other[0]) > 75 for other in rows[-1]):
                rows[-1].append(title)
        else:
            rows.append([title])
    if sum(map(len, rows)) < 2:
        return [rect]
    left, bottom, right, top = rect
    regions = []
    for i, row in enumerate(rows):
        lower = rows[i + 1][0][3] + 12 if i + 1 < len(rows) else bottom
        centers = sorted((b[0] + b[2]) / 2 for b in row)
        midpoints = [(a + b) / 2 for a, b in zip(centers, centers[1:])]
        if midpoints:
            offset = ((left + right) - (centers[0] + centers[-1])) / 2
            if abs(offset) < (right - left) / (4 * len(row)):
                midpoints = [x + offset for x in midpoints]
        limits = [left, *midpoints, right]
        regions.extend((x0, lower, x1, top) for x0, x1 in zip(limits, limits[1:]))
        top = lower
    return regions


class OcrEngine:
    def __init__(self):
        self._ocr = None
        self._ocr_failed: str | None = None

    def _get_ocr(self):
        if self._ocr is not None:
            return self._ocr
        if self._ocr_failed:
            raise RuntimeError(self._ocr_failed)
        try:
            from rapidocr_onnxruntime import RapidOCR

            self._ocr = RapidOCR()
            return self._ocr
        except Exception as e:  # pragma: no cover
            self._ocr_failed = "文字识别组件加载失败，请检查程序文件是否完整。"
            raise RuntimeError(self._ocr_failed) from e

    def ocr_image(self, path: Path) -> str:
        check_input_size(path)
        with Image.open(path) as image:
            if image.width * image.height > MAX_IMAGE_PIXELS or max(image.size) > MAX_IMAGE_EDGE:
                raise ValueError("图片分辨率过大，请缩小后重试。")
        engine = self._get_ocr()
        result, _ = engine(str(path))
        if not result:
            return ""
        # result: [(box, text, score), ...] —— 按 y 坐标排序拼行
        lines = []
        for box, text, _score in result:
            ys = [p[1] for p in box]
            lines.append((sum(ys) / len(ys), text))
        lines.sort(key=lambda x: x[0])
        return "\n".join(t for _, t in lines)

    def extract(self, path: Path) -> tuple[InvoiceFields, str]:
        """兼容单张发票的调用；批量导入请使用 extract_many。"""
        results = self.extract_many(path)
        first = next((r for r in results if not r.skip_import), results[0])
        return first.fields, first.text

    def extract_many(
        self, path: Path, cancelled: Callable[[], bool] | None = None,
    ) -> list[ExtractedInvoice]:
        path = Path(path)
        check_input_size(path)
        ext = path.suffix.lower()
        if ext == ".pdf":
            return self._extract_pdf(path, cancelled)
        if ext in _IMG_EXTS:
            text = self.ocr_image(path)
            return [ExtractedInvoice(parse_invoice_text(part), part, part=i)
                    for i, part in enumerate(split_invoice_text(text))]
        raise ValueError("不支持此文件类型，请选择发票文档或图片。")

    def _extract_pdf(self, path, cancelled):
        import pypdfium2 as pdfium

        results: list[ExtractedInvoice] = []
        last_page = 0
        with pdfium.PdfDocument(str(path)) as doc:
            if len(doc) > MAX_PDF_PAGES:
                raise ValueError(f"文档超过 {MAX_PDF_PAGES} 页，请拆分后再导入。")
            for i, page in enumerate(doc, 1):
                if cancelled and cancelled():
                    page.close()
                    break
                try:
                    for result in self._extract_pdf_page(page, i):
                        f = result.fields
                        previous = results[-1] if results else None
                        if (
                            previous and last_page == i - 1
                            and f.invoice_no and f.invoice_no == previous.fields.invoice_no
                            and f.invoice_code == previous.fields.invoice_code
                            and (not f.total_confirmed or not previous.fields.total_confirmed)
                        ):
                            merged = merge_prefer_richer(previous.fields, f)
                            if previous.fields.lines and f.lines:
                                merged.lines = previous.fields.lines + f.lines
                            previous.fields = merged
                            previous.text += "\n" + result.text
                        else:
                            results.append(result)
                        last_page = i
                finally:
                    page.close()
        return results or [ExtractedInvoice(parse_invoice_text(""), "")]

    def _extract_pdf_page(self, page, page_number: int) -> list[ExtractedInvoice]:
        width, height = page.get_size()
        bounds = (0, 0, width, height)
        text_page = page.get_textpage()
        try:
            raw = text_page.get_text_range()
            regions = _pdf_regions(text_page, bounds)
            if len(regions) > 1:
                texts = [text_page.get_text_bounded(*rect) for rect in regions]
                if all(parse_invoice_text(t).invoice_no for t in texts):
                    results = []
                    for i, (text, rect) in enumerate(zip(texts, regions)):
                        result = self._parse_pdf_region(text_page, text, rect)
                        if not result.fields.total_confirmed or not result.fields.seller:
                            x0, y0, x1, y1 = rect
                            results.extend(self._complete_pdf_page(
                                page, page_number, result, crop=(x0, y0, width - x1, height - y1), part=i,
                            ))
                        else:
                            result.page = page_number
                            result.part = i
                            results.append(result)
                    return results
            parts = split_invoice_text(raw)
            result = self._parse_pdf_region(text_page, raw, bounds) if len(parts) == 1 else None
        finally:
            text_page.close()
        if len(parts) > 1:
            return [ExtractedInvoice(parse_invoice_text(p), p, page_number, i)
                    for i, p in enumerate(parts)]

        return self._complete_pdf_page(page, page_number, result)

    @staticmethod
    def _parse_pdf_region(text_page, raw, rect):
        fields = parse_invoice_text(raw)
        if raw.strip():
            buyer, seller = _pdf_parties(text_page, rect)
            fields.buyer = buyer or fields.buyer
            fields.seller = seller or fields.seller
            rows = _pdf_detail_rows(text_page, rect)
            if rows and (fields.amount is None or abs(sum(row["amount"] for row in rows) - fields.amount) <= 0.10):
                fields.lines = rows
                first = rows[0]
                fields.project_name, fields.item_spec = first["name"], first["spec"]
                fields.quantity, fields.unit, fields.unit_price = first["qty"], first["unit"], first["unit_price"]
        return ExtractedInvoice(fields, raw)

    def _complete_pdf_page(self, page, page_number, result, *, crop=(0, 0, 0, 0), part=0):
        fields, text = result.fields, result.text
        invoice_page = bool(fields.invoice_no or fields.project_name or re.search(r"电子发票|发票号码|价税合计", text))
        if not fields.invoice_no or not fields.total_confirmed or not fields.seller:
            try:
                width, height = page.get_size()
                if not all(math.isfinite(n) and n > 0 for n in (width, height)):
                    raise ValueError("页面尺寸无效。")
                scale = min(200 / 72, (MAX_IMAGE_EDGE - 1) / max(width, height),
                            math.sqrt(MAX_IMAGE_PIXELS / width / height) * 0.999)
                if min(width, height) * scale < 8:
                    raise ValueError("页面尺寸过于狭长。")
                bitmap = page.render(scale=scale, crop=crop)
                try:
                    ocr_text = self._pil_to_text(bitmap.to_pil())
                finally:
                    bitmap.close()
                ocr_parts = split_invoice_text(ocr_text)
                if len(ocr_parts) > 1 and not fields.invoice_no:
                    return [ExtractedInvoice(parse_invoice_text(p), p, page_number, i)
                            for i, p in enumerate(ocr_parts)]
                if len(re.findall(r"电子发票\s*[（(]|增值税[专普][用通]发票", ocr_text)) > 1 and len(ocr_parts) == 1:
                    result.issues.append("同页可能有多张发票，请拆分扫描件后重新导入。")
                    if not invoice_page:
                        return [ExtractedInvoice(fields, ocr_text, page_number, part, result.issues, True)]
                ocr = parse_invoice_text(ocr_text)
                if not fields.invoice_no or not ocr.invoice_no or fields.invoice_no == ocr.invoice_no:
                    fields = merge_prefer_richer(fields, ocr)
                text = text if text.strip() else ocr_text
            except (ValueError, OSError, RuntimeError) as exc:
                message = error_text(exc, "扫描页无法识别，请检查原件。")
                result.issues.append(message)
                if not invoice_page:
                    return [ExtractedInvoice(fields, text, page_number, part, result.issues, True)]
        if not (invoice_page or fields.invoice_no or fields.project_name or "发票" in text):
            return []
        return [ExtractedInvoice(fields, text, page_number, part, result.issues)]

    def _pil_to_text(self, img: Image.Image) -> str:
        engine = self._get_ocr()
        import numpy as np

        arr = np.array(img.convert("RGB"))
        result, _ = engine(arr)
        if not result:
            return ""
        lines = []
        for box, text, _score in result:
            ys = [p[1] for p in box]
            lines.append((sum(ys) / len(ys), text))
        lines.sort(key=lambda x: x[0])
        return "\n".join(t for _, t in lines)


ENGINE = OcrEngine()
