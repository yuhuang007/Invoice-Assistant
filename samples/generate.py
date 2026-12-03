"""Regenerate the fictional PDFs used by the test suite (requires reportlab)."""
from pathlib import Path

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parent
AMOUNTS = (12.98, 40, 208, 51.90, 39, 109, 123.52, 128.52, 83.38)


def write_pdf(name, indices):
    pdf = canvas.Canvas(str(ROOT / name), invariant=True, pagesize=(595, 420))
    pdf.setTitle("Synthetic invoice test fixture")
    for index in indices:
        text = pdf.beginText(35, 390)
        text.setFont("STSong-Light", 12)
        text.setLeading(30)
        for line in (
            "电子发票（普通发票）",
            f"发票号码：{20000000000000000001 + index}",
            "开票日期：2026年01月01日",
            "购买方信息",
            "名称：示例学院",
            "销售方信息",
            f"名称：示例第{index + 1}号科技有限公司",
            "项目名称 规格型号 单位 数量 单价 金额 税率 税额",
            f"价税合计（小写）￥{AMOUNTS[index]:.2f}",
            "虚构测试数据",
        ):
            text.textLine(line)
        pdf.drawText(text)
        pdf.showPage()
    pdf.save()


if __name__ == "__main__":
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    for i, amount in enumerate(AMOUNTS):
        write_pdf(f"sample-{i + 1:02d}-{amount:.2f}.pdf", (i,))
    write_pdf("1-合并测试样例.pdf", range(len(AMOUNTS)))
