#!/usr/bin/env python3
"""Build the BriefReady Sigma project documentation PDF from Markdown."""

from pathlib import Path
import re

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    PageBreak,
    PageTemplate,
    Paragraph,
    Preformatted,
    Spacer,
    Table,
    TableStyle,
)

ROOT = Path(__file__).resolve().parent.parent
MD = ROOT / "docs" / "PROJECT_DOCUMENTATION.md"
OUT = ROOT / "docs" / "BriefReady_Sigma_Project_Documentation.pdf"

FONT_DIR = Path("/System/Library/Fonts/Supplemental")
pdfmetrics.registerFont(TTFont("ArialUni", str(FONT_DIR / "Arial Unicode.ttf")))
pdfmetrics.registerFont(TTFont("ArialBold", str(FONT_DIR / "Arial Bold.ttf")))
pdfmetrics.registerFontFamily(
    "ArialUni",
    normal="ArialUni",
    bold="ArialBold",
    italic="ArialUni",
    boldItalic="ArialBold",
)

NAVY = colors.HexColor("#172033")
BLUE = colors.HexColor("#2563EB")
LIGHT = colors.HexColor("#F1F5F9")
BORDER = colors.HexColor("#D7DEE8")

styles = {
    "h1": ParagraphStyle("h1", fontName="ArialBold", fontSize=18, leading=22, textColor=NAVY, spaceBefore=6, spaceAfter=10),
    "h2": ParagraphStyle("h2", fontName="ArialBold", fontSize=13, leading=17, textColor=BLUE, spaceBefore=14, spaceAfter=6),
    "h3": ParagraphStyle("h3", fontName="ArialBold", fontSize=11, leading=14, textColor=NAVY, spaceBefore=10, spaceAfter=4),
    "body": ParagraphStyle("body", fontName="ArialUni", fontSize=9.3, leading=13.6, textColor=NAVY, spaceAfter=5),
    "bullet": ParagraphStyle("bullet", fontName="ArialUni", fontSize=9.3, leading=13.2, textColor=NAVY, leftIndent=12, bulletIndent=2, spaceAfter=2),
    "quote": ParagraphStyle("quote", fontName="ArialUni", fontSize=9.3, leading=13.4, textColor=colors.HexColor("#475467"), leftIndent=14, rightIndent=10, spaceBefore=2, spaceAfter=6),
    "code": ParagraphStyle("code", fontName="Courier", fontSize=8.1, leading=10.6, textColor=NAVY, backColor=LIGHT, leftIndent=8, rightIndent=8, borderPadding=5, spaceBefore=4, spaceAfter=7),
    "cell": ParagraphStyle("cell", fontName="ArialUni", fontSize=8.2, leading=10.6, textColor=NAVY),
    "cellh": ParagraphStyle("cellh", fontName="ArialBold", fontSize=8.2, leading=10.6, textColor=colors.white),
    "cover_title": ParagraphStyle("cover_title", fontName="ArialBold", fontSize=28, leading=34, textColor=NAVY, alignment=TA_CENTER),
    "cover_sub": ParagraphStyle("cover_sub", fontName="ArialBold", fontSize=15, leading=20, textColor=BLUE, alignment=TA_CENTER),
    "cover_meta": ParagraphStyle("cover_meta", fontName="ArialUni", fontSize=10, leading=15, textColor=colors.HexColor("#475467"), alignment=TA_CENTER),
}


ASCII_MAP = {
    "│": "|",
    "├": "+",
    "└": "+",
    "┌": "+",
    "┐": "+",
    "┘": "+",
    "┬": "+",
    "┴": "+",
    "┼": "+",
    "─": "-",
    "▼": "v",
    "►": ">",
    "•": "*",
}


def ascii_safe(text: str) -> str:
    for src, dst in ASCII_MAP.items():
        text = text.replace(src, dst)
    return text


def inline(text: str) -> str:
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"`(.+?)`", r'<font name="Courier">\1</font>', text)
    text = re.sub(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)", r"<i>\1</i>", text)
    return text


def make_table(rows, avail):
    ncols = max(len(r) for r in rows)
    rows = [r + [""] * (ncols - len(r)) for r in rows]
    if ncols == 2:
        widths = [avail * 0.68, avail * 0.32]
    elif ncols == 3:
        widths = [avail * 0.22, avail * 0.18, avail * 0.60]
    else:
        widths = [avail / ncols] * ncols

    data = []
    for idx, row in enumerate(rows):
        style = styles["cellh"] if idx == 0 else styles["cell"]
        data.append([Paragraph(inline(cell.strip()), style) for cell in row])

    table = Table(data, colWidths=widths, repeatRows=1, hAlign="LEFT")
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), BLUE),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
            ]
        )
    )
    return table


def build_story(markdown: str):
    lines = markdown.splitlines()
    # Skip the markdown title/metadata block; the cover page replaces it.
    start = 0
    for i, line in enumerate(lines):
        if line.strip() == "---":
            start = i + 1
            break
    lines = lines[start:]

    avail = A4[0] - 2 * 20 * mm
    story = []
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        if not stripped:
            i += 1
            continue
        if stripped.startswith("```"):
            i += 1
            code_lines = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            i += 1
            story.append(Preformatted(ascii_safe("\n".join(code_lines)), styles["code"]))
            continue
        if stripped.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                row = lines[i].strip().strip("|")
                cells = [c.strip() for c in row.split("|")]
                if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
                    rows.append(cells)
                i += 1
            if rows:
                story.append(make_table(rows, avail))
                story.append(Spacer(1, 5))
            continue
        if stripped == "---":
            story.append(Spacer(1, 4))
            i += 1
            continue
        if stripped.startswith("# "):
            story.append(Paragraph(inline(stripped[2:]), styles["h1"]))
            i += 1
            continue
        if stripped.startswith("## "):
            story.append(Paragraph(inline(stripped[3:]), styles["h2"]))
            i += 1
            continue
        if stripped.startswith("### "):
            story.append(Paragraph(inline(stripped[4:]), styles["h3"]))
            i += 1
            continue
        if stripped.startswith("> "):
            story.append(Paragraph(inline(stripped[2:]), styles["quote"]))
            i += 1
            continue
        m = re.match(r"^(\d+)\.\s+(.*)$", stripped)
        if m:
            story.append(Paragraph(inline(m.group(2)), styles["bullet"], bulletText=f"{m.group(1)}."))
            i += 1
            continue
        if stripped.startswith("- "):
            story.append(Paragraph(inline(stripped[2:]), styles["bullet"], bulletText="•"))
            i += 1
            continue
        # Paragraph: gather until blank or a block marker.
        para = [stripped]
        i += 1
        while i < len(lines):
            nxt = lines[i].strip()
            if (
                not nxt
                or nxt.startswith(("#", "|", ">", "```"))
                or nxt == "---"
                or re.match(r"^\d+\.\s", nxt)
                or nxt.startswith("- ")
            ):
                break
            para.append(nxt)
            i += 1
        story.append(Paragraph(inline(" ".join(para)), styles["body"]))
    return story


def cover():
    story = [Spacer(1, 45 * mm)]
    story.append(Paragraph("BriefReady Sigma", styles["cover_title"]))
    story.append(Spacer(1, 4 * mm))
    story.append(Paragraph("Evidence-Backed Project Briefs", styles["cover_sub"]))
    story.append(Spacer(1, 14 * mm))
    story.append(Paragraph("<b>Project Documentation</b>", styles["cover_meta"]))
    story.append(Spacer(1, 3 * mm))
    story.append(Paragraph("Team QuadStack", styles["cover_meta"]))
    story.append(Paragraph("CodeCrafters India 2026 — Round 3 Final", styles["cover_meta"]))
    story.append(Spacer(1, 10 * mm))
    story.append(Paragraph("Live app: https://briefready-quadstack.onrender.com", styles["cover_meta"]))
    story.append(Paragraph("Repository: https://github.com/nevedarshan19-sketch/briefready-quadstack", styles["cover_meta"]))
    story.append(Spacer(1, 6 * mm))
    story.append(Paragraph("10 December 2026", styles["cover_meta"]))
    story.append(PageBreak())
    return story


def on_page(canvas, doc):
    canvas.saveState()
    canvas.setFont("ArialUni", 7.5)
    canvas.setFillColor(colors.HexColor("#667085"))
    canvas.drawString(20 * mm, 10 * mm, "BriefReady Sigma — Project Documentation")
    canvas.drawRightString(A4[0] - 20 * mm, 10 * mm, f"Page {doc.page}")
    canvas.setStrokeColor(BORDER)
    canvas.setLineWidth(0.4)
    canvas.line(20 * mm, 13 * mm, A4[0] - 20 * mm, 13 * mm)
    canvas.restoreState()


def main():
    markdown = MD.read_text(encoding="utf-8")
    doc = BaseDocTemplate(
        str(OUT),
        pagesize=A4,
        leftMargin=20 * mm,
        rightMargin=20 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
        title="BriefReady Sigma — Project Documentation",
        author="Team QuadStack",
    )
    frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="main")
    doc.addPageTemplates([PageTemplate(id="page", frames=[frame], onPage=on_page)])
    doc.build(cover() + build_story(markdown))
    print(f"Wrote {OUT} ({OUT.stat().st_size:,} bytes, {doc.page} pages)")


if __name__ == "__main__":
    main()
