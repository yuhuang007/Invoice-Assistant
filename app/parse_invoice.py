"""发票文本字段解析。

金额解析强规则：
- 全角/异体负号（－—−–等）统一为 ASCII '-';
- 清洗零宽字符、人民币前缀、千分位空格；
- 价税合计优先；负号（红字发票）必须保留。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from unicodedata import normalize

# OCR 常把 '-' 误识为下列字符；凡出现在数字紧邻位置均视为负号
_NEG_ALIASES = "－—−–ー─﹣-guidel"  # keep conservative below in code
_MINUS_CHARS = "－—−–ー─﹣−‐‑‒–—―"
_ZERO_WIDTH = "​‌‍﻿­"
# Keep spaces inside an item-column value distinct from column separators.
ITEM_NAME_SPACE = "\u2060"


def _normalize_text(text: str) -> str:
    if not text:
        return ""
    t = text
    for ch in _ZERO_WIDTH:
        t = t.replace(ch, "")
    for m in _MINUS_CHARS:
        t = t.replace(m, "-")
    t = t.replace("￥", "¥").replace("元", "元")
    # 常见 OCR 误识：数字前的「一」在金额上下文视为负号（仅在紧贴数字时处理，见 parse_amount）
    return t


def parse_amount(raw: str) -> float | None:
    """解析金额字符串为 float；无法解析返回 None。负号严格保留。"""
    if raw is None:
        return None
    t = _normalize_text(str(raw)).strip()
    t = t.replace("人民币", "").replace("RMB", "").replace("rmb", "")
    t = t.replace(" ", "").replace("\t", "")
    t = re.sub(r"[¥￥$]", "", t)
    # 数字紧邻的「一」视为负号（OCR 误识场景：-12.5 → 一12.5）
    t = re.sub(r"(?<![0-9])一(?=\d)", "-", t)
    t = re.sub(r"(?<![0-9])l(?=\d)", "-", t, flags=re.I)
    m = re.search(r"[-+]?\d[\d,]*(?:\.\d+)?", t)
    if not m:
        return None
    s = m.group(0).replace(",", "")
    if s in ("+", "-", ""):
        return None
    try:
        return float(Decimal(s))
    except (InvalidOperation, ValueError):
        return None


def _excel_serial(d: date) -> int:
    return (d - date(1899, 12, 30)).days


@dataclass
class InvoiceFields:
    invoice_no: str = ""
    invoice_code: str = ""
    invoice_date: str = ""  # YYYY-MM-DD
    invoice_date_serial: int | None = None
    amount: float | None = None
    amount_raw: str = ""
    total_confirmed: bool = False
    seller: str = ""
    buyer: str = ""
    project_name: str = ""
    item_spec: str = ""
    quantity: str = ""
    unit: str = ""
    unit_price: float | None = None
    lines: list[dict] = field(default_factory=list)  # 明细行：name/spec/qty/unit/price/amount
    warnings: list[str] = field(default_factory=list)


_RE_DIGIT_RUN = r"[0-9０-９]+(?:[ \t\u3000]+[0-9０-９]+)*"
_RE_INVOICE_NO = re.compile(rf"发票号码\s*[:：]?\s*({_RE_DIGIT_RUN})(?![0-9０-９])")
_RE_INVOICE_NO_LINE = re.compile(r"^([0-9]{20})\s*$")
_RE_INVOICE_CODE = re.compile(rf"发票代码\s*[:：]?\s*({_RE_DIGIT_RUN})(?![0-9０-９])")
_RE_INVOICE_HEADER = re.compile(r"(?m)^[ \t]*(?:电子发票|增值税(?:电子)?[专普][用通]发票)")
_RE_DATE = re.compile(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日")
_RE_DATE_SLASH = re.compile(r"(\d{4})\s*[/\-年]\s*(\d{1,2})\s*[/\-月]\s*(\d{1,2})")
_RE_TOTAL_GENERIC = re.compile(r"[¥￥]\s*([-−—–]?\s*[\d,]+(?:\.\d{1,2})?)")
_RE_TOTAL_SAMELINE = re.compile(
    r"(?:价税合计|小写)[^\n¥￥]*[¥￥]\s*([-−—–]?\s*[\d,]+(?:\.\d{1,2})?)"
)
_RE_PROJECT = re.compile(r"\*[^*\s]{1,40}\*[^*\s]{0,200}")
_RE_NAME_LABEL = re.compile(r"(?<!项目)名\s*称\s*[:：]")
_RE_QTY = re.compile(r"(\d+(?:\.\d+)?)\s*(个|只|件|台|套|条|根|支|盒|包|块|张|pcs|PCS|PCS\.?)", re.I)
_RE_TAX_ID = re.compile(r"^[0-9A-Z]{15,20}$")
_RE_CN_MONEY_LINE = re.compile(r"[零壹贰叁肆伍陆柒捌玖拾佰仟万亿圆角分整]{2,}")
_ORG_HINTS = (
    "公司", "学院", "大学", "医院", "中心", "商行", "商店", "超市", "酒店", "事务所",
    "合作社", "工作室", "科技", "个体", "经营部", "门市", "厂", "店", "税务", "有限",
)


def _extract_total_raw(t: str) -> str | None:
    """价税合计（小写）。多数版式标签与数值不同行，
    优先匹配「中文大写金额 + ¥数值」所在行。"""
    m = _RE_TOTAL_SAMELINE.search(t)
    if m:
        return m.group(1).replace(" ", "")
    for line in t.splitlines():
        if _RE_CN_MONEY_LINE.search(line):
            m2 = _RE_TOTAL_GENERIC.search(line)
            if m2:
                return m2.group(1).replace(" ", "")
    idx = t.find("小写")
    if idx >= 0:
        m3 = _RE_TOTAL_GENERIC.search(t[idx: idx + 120])
        if m3:
            return m3.group(1).replace(" ", "")
    return None


def _pick_buyer_seller(a: str, b: str) -> tuple[str, str]:
    """判断 (a, b) 中谁是购买方。版式顺序不稳定：
    有的购→销，有的销→购。经验规则：高校/学院名一侧为购买方。"""
    if not a or not b or a == b:
        return a or b, b or a
    acad = re.compile(r"(学院|大学|学校)")
    a_is = bool(acad.search(a))
    b_is = bool(acad.search(b))
    if a_is and not b_is:
        return a, b  # a=购买方(学校), b=销售方
    if b_is and not a_is:
        return b, a
    return a, b  # 默认前购后销


def _norm_nospace(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


def normalize_invoice_number(value: str) -> str:
    value = _norm_nospace(normalize("NFKC", value or ""))
    return value if re.fullmatch(r"[0-9]{8,24}", value) else ""


def split_invoice_text(text: str) -> list[str]:
    starts = [m.start() for m in _RE_INVOICE_HEADER.finditer(text)]
    if len(starts) < 2:
        return [text]
    parts = [text[start:stop] for start, stop in zip([0, *starts[1:]], [*starts[1:], len(text)])]
    return parts if all("发票号码" in _norm_nospace(part) for part in parts) else [text]


def _is_tax_id_line(ln: str) -> bool:
    text = _norm_nospace(ln).upper()
    return bool(_RE_TAX_ID.fullmatch(text) or re.fullmatch(r"[0-9A-Z]{36}", text))


def _is_amount_line(ln: str) -> bool:
    return ("¥" in ln) or ("￥" in ln) or ("价税合计" in ln)


def _is_party_stop(ln: str) -> bool:
    """明细表/合计区起始行：参与方信息到此结束。"""
    s = _norm_nospace(ln)
    if _is_amount_line(ln):
        return True
    if ln.startswith("项目名称") or _RE_PROJECT.search(ln):
        return True
    return s in ("合计", "小写", "（小写）", "(小写)", "开票人：", "开票人:")


_PARTY_LABELS = {
    "购买方", "销售方", "购买方信息", "销售方信息", "信息", "备注",
    "购", "买", "方", "销", "售", "信", "息", "备", "注",
    "名称", "名称：", "名称:", "开票人", "开票人：", "开票人:", "税务代开",
    # 非发票报表（汇总表/清单）中的表头词，避免被当成机构名
    "内容摘要", "金额", "下载次数", "序号", "合计", "明细", "单价", "数量",
}

_CJK = r"\u4e00-\u9fff"


def _clean_name(s: str) -> str:
    """去掉中日韩文字之间的空格（OCR 常把公司名拆开）。"""
    return re.sub(rf"(?<=[{_CJK}])\s+(?=[{_CJK}])", "", (s or "").strip())


def is_party_name(value: str) -> bool:
    text = _norm_nospace(value).strip(":：")
    return (
        2 <= len(text) <= 80
        and not _is_tax_id_line(text)
        and not _RE_PROJECT.search(text)
        and text not in _PARTY_LABELS
        and not any(k in text for k in ("识别号", "信用代码", "开票人", "发票号码", "开票日期"))
        and bool(re.search(rf"[{_CJK}]", text) or re.search(r"\b(?:Ltd|LLC|Inc)\b", value, re.I))
    )


def _extract_parties(t: str) -> tuple[str, str]:
    """返回 (购买方, 销售方)。

    版式差异很大：购销顺序可能互换、名称与税号可能并排合并到同一行、
    税号可能被空格打散。做法：以全文最后一个「发票号码/开票日期」行为锚点，
    取其后到明细表/合计区之前的行作为参与方区域，剔除税号、标签、金额、
    纯数字发票号后得到名称候选。
    """
    lines = [ln.strip() for ln in t.splitlines() if ln.strip()]
    named = {"购买方": "", "销售方": ""}
    role = ""
    explicit = []
    for ln in lines:
        key = _norm_nospace(ln)
        if key in {"购买方", "购买方信息", "销售方", "销售方信息"}:
            role = key[:3]
        if _is_party_stop(ln):
            role = ""
        labels = list(_RE_NAME_LABEL.finditer(ln))
        if len(labels) == 1:
            value = ln[labels[0].end():].strip()
            value = re.split(r"(?:统一社会信用代码|纳税人识别号)", value)[0].strip(" :：")
            if is_party_name(value):
                explicit.append(value)
                if role:
                    named[role] = value
    if named["销售方"] or (named["购买方"] and len(explicit) < 2):
        return _clean_name(named["购买方"]), _clean_name(named["销售方"])
    if len(explicit) == 2:
        return tuple(map(_clean_name, _pick_buyer_seller(*explicit)))
    anchor = -1
    for i, ln in enumerate(lines):
        if (
            _RE_INVOICE_NO.search(ln)
            or _RE_INVOICE_NO_LINE.match(_norm_nospace(ln))
            or _RE_DATE.search(ln)
        ):
            anchor = i
    start = anchor + 1
    stop = len(lines)
    for i in range(start, len(lines)):
        if _is_party_stop(lines[i]):
            stop = i
            break
    region = lines[start:stop]

    def _collect(cands: list[str]) -> list[str]:
        out: list[str] = []
        for ln in cands:
            if _is_tax_id_line(ln):
                continue
            norm = _norm_nospace(ln)
            if not norm or norm in _PARTY_LABELS or len(norm) < 2:
                continue
            if any(
                k in ln
                for k in (
                    "纳税人识别号", "购买方", "销售方", "开票人", "电子发票",
                    "统一社会信用", "注册号", "商标",
                )
            ):
                continue
            m_lbl = _RE_NAME_LABEL.match(ln)
            if m_lbl:
                cleaned = ln[m_lbl.end():].strip("：: ")
            else:
                cleaned = ln.strip("：: ")
            norm_clean = _norm_nospace(cleaned)
            if not norm_clean or norm_clean in _PARTY_LABELS or len(norm_clean) < 2:
                continue
            if "名称" in cleaned or "发票" in cleaned or "税率" in cleaned:
                continue
            if "部门" in cleaned or "附单据" in cleaned:
                continue
            if re.fullmatch(r"\d{15,}", norm_clean):  # 发票号码
                continue
            if re.fullmatch(r"[¥￥0-9.,%\-]+", norm_clean):  # 金额/税率
                continue
            if not is_party_name(cleaned) or cleaned.endswith("税务局"):
                continue
            out.append(cleaned)
        return out

    name_lines = _collect(region)

    if len(name_lines) < 2:
        # 兜底：在「名称：」标签与明细表头之间再找一次
        extra: list[str] = []
        for i, ln in enumerate(lines):
            if "名称" in ln and i > anchor:
                extra = _collect(lines[i + 1 : i + 8])
                break
        if len(extra) > len(name_lines):
            name_lines = extra

    if len(name_lines) >= 2:
        b, s = _pick_buyer_seller(name_lines[0], name_lines[1])
        return _clean_name(b), _clean_name(s)

    if len(name_lines) == 1 and any(len(_RE_NAME_LABEL.findall(ln)) == 2 for ln in region):
        parts = re.split(r"\s+", name_lines[0])
        if len(parts) == 2 and all(is_party_name(p) for p in parts):
            b, s = _pick_buyer_seller(parts[0], parts[1])
            return _clean_name(b), _clean_name(s)

    if name_lines:
        return "", ""

    # 最后兜底：全文找形似机构名的行
    orgs = [
        ln
        for ln in lines
        if any(h in ln for h in _ORG_HINTS)
        and len(ln) <= 40
        and is_party_name(ln)
        and "发票" not in ln
        and "名称" not in ln
        and not ln.endswith("税务局")
        and not _is_amount_line(ln)
    ]
    if len(orgs) >= 2:
        b, s = _pick_buyer_seller(orgs[0], orgs[-1])
        return _clean_name(b), _clean_name(s)
    return "", ""


_RE_LINE_TAX = re.compile(
    r"(-?\d+\.\d+)\s+(-?\d+\.\d+)\s+\d{1,3}\s*%\s+(-?\d+\.\d+)"
)
_RE_LINE_TAX_TIGHT = re.compile(
    r"(-?\d+\.\d+)\s+\d{1,3}\s*%\s+(-?\d+\.\d+)"
)
_RE_LINE_FREE = re.compile(r"元\s+(\d+)\s+(\d+\.\d+)\s+(\d+\.\d+)")
_RE_UNIT_QTY = re.compile(
    r"(个|只|件|台|套|条|根|支|盒|包|块|张|次|卷|盘|瓶|桶|米|组|对|副|双|片|枚|颗|粒|管|袋|箱|辆|pcs)"
    r"\s+(\d+(?:\.\d+)?)",
    re.I,
)


def _parse_detail_block(block: str) -> dict | None:
    """解析一个明细块（项目名 + 可能跨行的规格/数量/金额）。"""
    mp = _RE_PROJECT.search(block)
    if not mp:
        return None
    name = mp.group(0).replace(ITEM_NAME_SPACE, " ")
    rest = block[mp.end():]
    # 项目名称跨行续写：仅当紧随其后的纯中文词后面是英文/数字/单位/结尾时才并入
    # （避免把规格「拨码一位 蓝色」误并进名称）
    m_cont = None if ITEM_NAME_SPACE in mp.group(0) else re.match(r"\s*([一-龥]{2,8})(?=\s|$)", rest)
    if m_cont:
        after = rest[m_cont.end() :].lstrip()
        if (
            not after
            or re.match(r"[A-Za-z0-9【\[]", after)
            or re.match(
                r"(?:个|只|件|台|套|条|根|支|盒|包|块|张|次|pcs)\s", after, re.I
            )
        ):
            name = name + m_cont.group(1)
            rest = rest[m_cont.end() :]
    qty, unit, amount, unit_price = "", "", None, None
    m_q = _RE_UNIT_QTY.search(rest)
    if m_q:
        unit, qty = m_q.group(1), m_q.group(2)
    # 含税：单价 金额 税率 税额 → 行金额 = 金额 + 税额
    m_t = _RE_LINE_TAX.search(rest)
    if m_t:
        base = float(m_t.group(2))
        tax = float(m_t.group(3))
        amount = round(base + tax, 2)
        # 无「单位+数量」时（如只有「2 75.26 150.52 13% 19.57」），
        # 从单价前提取数量并用「数量×未税单价≈未税金额」校验
        if not qty:
            m_q2 = re.search(r"(\d{1,4})\s*$", rest[: m_t.start()])
            if m_q2:
                cand = float(m_q2.group(1))
                up_base = float(m_t.group(1))
                if cand and abs(cand * up_base - base) <= 0.05:
                    qty = m_q2.group(1)
        q = float(qty) if qty else None
        unit_price = round(amount / q, 4) if q else round(amount, 4)
    else:
        m_tt = _RE_LINE_TAX_TIGHT.search(rest)
        if m_tt:
            base = float(m_tt.group(1))
            tax = float(m_tt.group(2))
            amount = round(base + tax, 2)
            q = float(qty) if qty else None
            unit_price = round(amount / q, 4) if q else round(amount, 4)
        else:
            m_f = _RE_LINE_FREE.search(rest)
            if m_f:
                qty = qty or m_f.group(1)
                unit_price = float(m_f.group(2))
                amount = float(m_f.group(3))
    if money := (m_t or m_tt):
        spec = rest[:m_q.start() if m_q else money.start()] + " " + rest[money.end():]
    else:
        spec = rest
    if m_q and not (m_t or m_tt):
        spec = (rest[: m_q.start()] + rest[m_q.end():]).strip()
    if ITEM_NAME_SPACE in mp.group(0):
        spec_parts = spec.split()
        if spec_parts and "-" in spec_parts[0]:
            spec = "".join(spec_parts)
    spec = re.sub(r"\d+\s*[%％]", " ", spec)
    spec = re.sub(r"\s+", " ", spec).strip(" %％*")
    return {
        "name": name,
        "spec": spec[:120],
        "qty": qty or "1",
        "unit": unit,
        "unit_price": unit_price,
        "amount": amount,
        "_has_qty": bool(qty),
    }


def parse_invoice_text(text: str) -> InvoiceFields:
    f = InvoiceFields()
    t = _normalize_text(text or "")

    m = _RE_INVOICE_NO.search(t)
    if m:
        f.invoice_no = normalize_invoice_number(m.group(1))
    if not f.invoice_no:
        for line in t.splitlines():
            m2 = _RE_INVOICE_NO_LINE.match(_norm_nospace(normalize("NFKC", line)))
            if m2:
                f.invoice_no = m2.group(1)
                break
    code = _RE_INVOICE_CODE.search(t)
    if code:
        value = normalize_invoice_number(code.group(1))
        if len(value) in (10, 12):
            f.invoice_code = value

    m = _RE_DATE.search(t) or _RE_DATE_SLASH.search(t)
    if m:
        try:
            d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            f.invoice_date = d.isoformat()
            f.invoice_date_serial = _excel_serial(d)
        except ValueError:
            f.warnings.append("日期无效")

    # 金额：价税合计（小写），负号必须保留
    raw_amt = _extract_total_raw(t)
    if raw_amt is not None:
        f.amount_raw = raw_amt
        f.total_confirmed = True
    else:
        cands = _RE_TOTAL_GENERIC.findall(t)
        if cands:
            f.amount_raw = cands[-1]
            f.warnings.append("未找到价税合计，取末位¥金额")
    f.amount = parse_amount(f.amount_raw)

    f.buyer, f.seller = _extract_parties(t)

    # 项目名称：首个 *大类*小类
    mp = _RE_PROJECT.search(t)
    if mp:
        f.project_name = mp.group(0).replace(ITEM_NAME_SPACE, " ").strip()

    # 明细行：*项目 规格 单位 数量 单价 金额 税率 税额（可能跨行）
    raw_lines = [ln.strip() for ln in t.splitlines()]
    i = 0
    stop_re = re.compile(r"合\s*计|价税|购买|销售方|名称|备注|开票人|统一社会|电子发票|发票号码|开票日期")

    def _stop(line: str) -> bool:
        return bool(stop_re.search(line))

    while i < len(raw_lines):
        ln = raw_lines[i]
        if "*" in ln and _RE_PROJECT.search(ln):
            block = ln
            j = i + 1
            while (
                j < len(raw_lines)
                and not _RE_PROJECT.search(raw_lines[j])
                and len(block) < 600
                and j - i <= 12
                and not _stop(raw_lines[j])
            ):
                if raw_lines[j]:
                    block += " " + raw_lines[j]
                j += 1
            parsed = _parse_detail_block(block)
            if parsed and parsed.get("amount") is not None:
                prev = f.lines[-1] if f.lines else None
                # 无「单位+数量」且项目名与上一行相同 → 折扣/续行，并入上一行
                is_continuation = (
                    not parsed.get("_has_qty")
                    and prev is not None
                    and prev.get("name") == parsed.get("name")
                    and prev.get("amount") is not None
                )
                if is_continuation:
                    prev["amount"] = round(float(prev["amount"]) + float(parsed["amount"]), 2)
                    try:
                        qf = float(prev.get("qty") or 0)
                        if qf:
                            prev["unit_price"] = round(prev["amount"] / qf, 4)
                    except (TypeError, ValueError):
                        pass
                else:
                    parsed.pop("_has_qty", None)
                    f.lines.append(parsed)
            i = j
        else:
            i += 1
    if f.lines:
        first = f.lines[0]
        f.item_spec = first["spec"]
        f.quantity = first["qty"]
        f.unit = first["unit"]
        f.unit_price = first["unit_price"]
        if first.get("name"):
            f.project_name = first["name"]
    if f.amount is None:
        f.warnings.append("金额未识别")
    if not f.invoice_no:
        f.warnings.append("发票号码未识别")
    return f


def merge_prefer_richer(a: InvoiceFields, b: InvoiceFields) -> InvoiceFields:
    """合并文本层与 OCR 结果：非空字段优先取 a，b 补全缺失。"""
    amount_source = b if a.amount is None or (b.total_confirmed and not a.total_confirmed) else a
    out = InvoiceFields(
        invoice_no=a.invoice_no or b.invoice_no,
        invoice_code=a.invoice_code or b.invoice_code,
        invoice_date=a.invoice_date or b.invoice_date,
        invoice_date_serial=a.invoice_date_serial or b.invoice_date_serial,
        amount=amount_source.amount,
        amount_raw=amount_source.amount_raw,
        total_confirmed=amount_source.total_confirmed,
        seller=a.seller or b.seller,
        buyer=a.buyer or b.buyer,
        project_name=a.project_name or b.project_name,
        item_spec=a.item_spec or b.item_spec,
        quantity=a.quantity or b.quantity,
        unit=a.unit or b.unit,
        unit_price=a.unit_price if a.unit_price is not None else b.unit_price,
        lines=a.lines or b.lines,
    )
    if out.amount is None:
        out.warnings.append("金额未识别")
    elif not out.total_confirmed:
        out.warnings.append("未找到价税合计，取末位¥金额")
    if not out.invoice_no:
        out.warnings.append("发票号码未识别")
    return out
