import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.parse_invoice import parse_amount, parse_invoice_text  # noqa: E402


def test_amount_matrix():
    assert parse_amount("¥12.98") == 12.98
    assert parse_amount("12.98") == 12.98
    assert parse_amount("￥1,234.56") == 1234.56
    assert parse_amount("¥-12.98") == -12.98
    assert parse_amount("¥－12.98") == -12.98  # 全角负号
    assert parse_amount("¥—12.98") == -12.98
    assert parse_amount("¥−12.98") == -12.98
    assert parse_amount("人民币-12.98") == -12.98
    assert parse_amount("一12.98") == -12.98  # OCR 误识
    assert parse_amount("¥ 12.98") == 12.98
    assert parse_amount("") is None
    assert parse_amount("abc") is None
    assert parse_amount("¥-1,000.00") == -1000.0


SAMPLE = """电子发票（普通发票）
发票号码：20000000000000000001
开票日期：2026年08月05日
购买方信息
统一社会信用代码/纳税人识别号：
名称： 示例学院
销售方信息
统一社会信用代码/纳税人识别号：
名称： 示例开票方
项目名称 规格型号 单 位 数 量 单 价 金 额 税率/征收率 税 额
合 计
价税合计（大写） （小写）¥12.98
*电子元件*电子元器件 拨码一位 蓝色（5只） 个 2 2.17 4.35 13% 0.56
"""


def test_parse_sample():
    f = parse_invoice_text(SAMPLE)
    assert f.invoice_no == "20000000000000000001"
    assert f.invoice_date == "2026-08-05"
    assert f.amount == 12.98
    assert f.seller == "示例开票方"
    assert f.buyer == "示例学院"
    assert f.project_name == "*电子元件*电子元器件"


def test_parse_negative_invoice():
    text = SAMPLE.replace("¥12.98", "¥-12.98").replace("（小写）¥-12.98", "（小写）¥-12.98")
    f = parse_invoice_text(text)
    assert f.amount == -12.98


if __name__ == "__main__":
    test_amount_matrix()
    test_parse_sample()
    test_parse_negative_invoice()
    print("parse tests OK")
