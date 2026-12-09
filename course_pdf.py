"""PDF handouts for the reports and gradebook."""
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def chinese_font():
    name = "CourseChinese"
    if name in pdfmetrics.getRegisteredFontNames():
        return name
    for path in (Path("C:/Windows/Fonts/msyh.ttc"), Path("C:/Windows/Fonts/simhei.ttf")):
        if path.is_file():
            pdfmetrics.registerFont(TTFont(name, str(path)))
            return name
    name = "STSong-Light"
    pdfmetrics.registerFont(UnicodeCIDFont(name))
    return name


def build_pdf(title, subtitle, blocks):
    stream = BytesIO()
    doc = SimpleDocTemplate(stream, pagesize=A4, title=title, author="智训批",
                            leftMargin=42, rightMargin=42, topMargin=39, bottomMargin=48)
    font = chinese_font()
    def paragraph(content, size, color="#273b32", gap=5, keep=False):
        style = ParagraphStyle("course", fontName=font, fontSize=size, leading=size * 1.55,
                               textColor=colors.HexColor(color), spaceAfter=gap, wordWrap="CJK",
                               keepWithNext=keep)
        return Paragraph(escape(str(content)).replace("\n", "<br/>"), style)

    story = [paragraph(title, 21), paragraph(subtitle, 10, "#55695e", 14)]
    for kind, content in blocks:
        if kind == "table":
            cells = [[paragraph(cell, 9, gap=0) for cell in row] for row in content]
            if not cells:
                continue
            table = Table(cells, colWidths=[(doc.width - 12) / len(cells[0])] * len(cells[0]), repeatRows=1,
                          splitByRow=1, splitInRow=1, hAlign="LEFT")
            table.setStyle(TableStyle([("BACKGROUND", (0,0), (-1,0), colors.HexColor("#e6ede8")),
                                       ("VALIGN", (0,0), (-1,-1), "TOP"),
                                       ("INNERGRID", (0,0), (-1,-1), .25, colors.HexColor("#d5ded7"))]))
            story.extend([table, Spacer(1, 9)])
        elif kind == "heading":
            story.extend([Spacer(1, 5), paragraph(content, 14, "#175543", keep=True)])
        elif kind == "red":
            story.append(paragraph(content, 10, "#a3332d", 7))
        else:
            story.append(paragraph(content, 10 if kind == "note" else 11))

    def footer(canvas, document):
        canvas.setFont(font, 9)
        canvas.setFillColor(colors.HexColor("#64756a"))
        canvas.drawString(43, 23, "智训批 · 工程训练")
        canvas.drawRightString(A4[0] - 43, 23, str(document.page))
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return stream.getvalue()


def annotated_pdf(report):
    result = report["result"]
    sources = {"sample": "示例评语", "deepseek": "DeepSeek 批改", "teacher": "教师复核"}
    caption = f'{report["student"]}  {report["studentNo"]}  ｜  {sources.get(result["source"], "批改结果")}  ｜  {result["score"]} 分'
    blocks = [("heading", "总体评语"), ("text", result["summary"]), ("heading", "报告原文与批注")]
    remaining = list(enumerate(result.get("items", []), 1))
    for para in report["text"].split("\n\n"):
        blocks.append(("text", para))
        for index, item in remaining.copy():
            if item["quote"] in para:
                blocks.append(("red", f'批注 {index}  “{item["quote"]}”  {item["comment"]}'))
                remaining.remove((index, item))
    for index, item in remaining:
        blocks.append(("red", f'批注 {index}  {item["quote"]}  {item["comment"]}'))
    blocks.extend([("heading", "改进建议"), ("text", result["suggestion"])])
    return build_pdf(report["title"], caption, blocks)
