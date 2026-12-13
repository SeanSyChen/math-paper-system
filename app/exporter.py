"""试卷导出：Word（python-docx）与 PDF（reportlab）。"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Cm, Pt

from .constants import QUESTION_TYPES

CN_NUM = ["一", "二", "三", "四", "五", "六", "七", "八"]


def _sections(paper: dict) -> list[tuple[str, list[dict]]]:
    sec = paper.get("sections") or {}
    return [(t, sec[t]) for t in QUESTION_TYPES if sec.get(t)]


def _header_lines(paper: dict) -> tuple[str, str]:
    grade = paper.get("grade") or 3
    semester = paper.get("semester") or 1
    title = paper.get("title") or f"{grade}年级{'上' if semester == 1 else '下'}册数学测试卷"
    total = paper.get("total_score") or 0
    sub = f"（时间：{paper.get('duration', 60)} 分钟    满分：{int(total) if float(total).is_integer() else total} 分）"
    return title, sub


# --------------------------------- Word ---------------------------------
def _set_run(run, size=10.5, bold=False, font="宋体"):
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.name = font
    run._element.rPr.rFonts.set(qn("w:eastAsia"), font)


def export_docx(paper: dict, out_path: Path) -> Path:
    doc = Document()
    section = doc.sections[0]
    section.page_height, section.page_width = Cm(29.7), Cm(21.0)
    section.top_margin, section.bottom_margin = Cm(2.0), Cm(2.0)
    section.left_margin, section.right_margin = Cm(2.2), Cm(2.0)

    style = doc.styles["Normal"]
    style.font.name = "宋体"
    style.font.size = Pt(10.5)
    style.element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")

    title, sub = _header_lines(paper)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _set_run(p.add_run(title), 18, True, "黑体")
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _set_run(p.add_run(sub), 10.5)

    p = doc.add_paragraph()
    _set_run(p.add_run("班级：____________　姓名：____________　学号：__________　得分：__________"), 10.5)
    doc.add_paragraph()

    no = 0
    for idx, (qtype, qs) in enumerate(_sections(paper)):
        per = qs[0].get("score", 0) if qs else 0
        subtotal = sum(q.get("score", 0) for q in qs)
        head = f"{CN_NUM[idx]}、{qtype}题（每小题 {_num(per)} 分，共 {_num(subtotal)} 分）"
        p = doc.add_paragraph()
        _set_run(p.add_run(head), 12, True, "黑体")
        for q in qs:
            no += 1
            p = doc.add_paragraph()
            p.paragraph_format.space_after = Pt(3)
            _set_run(p.add_run(f"{no}. {q['stem']}"), 10.5)
            if q.get("options"):
                p = doc.add_paragraph()
                p.paragraph_format.left_indent = Cm(0.6)
                _set_run(p.add_run("　　".join(q["options"])), 10.5)
        doc.add_paragraph()

    doc.add_page_break()
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _set_run(p.add_run("参考答案与解析"), 16, True, "黑体")
    doc.add_paragraph()
    no = 0
    for qtype, qs in _sections(paper):
        for q in qs:
            no += 1
            p = doc.add_paragraph()
            _set_run(p.add_run(f"{no}. {q['answer']}"), 10.5, True)
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.6)
            _set_run(p.add_run(
                f"【解析】{q.get('analysis') or '略'}　【知识点】{q.get('knowledge_name', '')}"
                f"　【难度】{q.get('difficulty', '')}"), 9.5)
    doc.save(str(out_path))
    return out_path


def _num(x) -> str:
    try:
        v = float(x)
        return str(int(v)) if v.is_integer() else f"{v:g}"
    except (TypeError, ValueError):
        return str(x)


# --------------------------------- PDF ---------------------------------
def export_pdf(paper: dict, out_path: Path) -> Path:
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.platypus import (PageBreak, Paragraph, SimpleDocTemplate, Spacer)

    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    font = "STSong-Light"
    title_style = ParagraphStyle("t", fontName=font, fontSize=18, leading=26, alignment=TA_CENTER)
    sub_style = ParagraphStyle("s", fontName=font, fontSize=10.5, leading=18, alignment=TA_CENTER)
    head_style = ParagraphStyle("h", fontName=font, fontSize=12, leading=20, spaceBefore=8,
                                spaceAfter=4)
    body_style = ParagraphStyle("b", fontName=font, fontSize=10.5, leading=19, firstLineIndent=0)
    opt_style = ParagraphStyle("o", fontName=font, fontSize=10.5, leading=19, leftIndent=18)
    ans_style = ParagraphStyle("a", fontName=font, fontSize=9.5, leading=17, leftIndent=18)

    doc = SimpleDocTemplate(str(out_path), pagesize=A4, leftMargin=2.2 * cm,
                            rightMargin=2.0 * cm, topMargin=2.0 * cm, bottomMargin=2.0 * cm,
                            title=paper.get("title", "数学试卷"))
    flow = []
    title, sub = _header_lines(paper)
    flow.append(Paragraph(escape(title), title_style))
    flow.append(Paragraph(escape(sub), sub_style))
    flow.append(Spacer(1, 8))
    flow.append(Paragraph("班级：____________　姓名：____________　学号：__________　得分：__________",
                          body_style))
    flow.append(Spacer(1, 10))

    no = 0
    for idx, (qtype, qs) in enumerate(_sections(paper)):
        per = qs[0].get("score", 0) if qs else 0
        subtotal = sum(q.get("score", 0) for q in qs)
        flow.append(Paragraph(
            escape(f"{CN_NUM[idx]}、{qtype}题（每小题 {_num(per)} 分，共 {_num(subtotal)} 分）"),
            head_style))
        for q in qs:
            no += 1
            flow.append(Paragraph(escape(f"{no}. {q['stem']}"), body_style))
            if q.get("options"):
                flow.append(Paragraph(escape("　　".join(q["options"])), opt_style))
            flow.append(Spacer(1, 4))

    flow.append(PageBreak())
    flow.append(Paragraph("参考答案与解析", title_style))
    flow.append(Spacer(1, 12))
    no = 0
    for qtype, qs in _sections(paper):
        for q in qs:
            no += 1
            flow.append(Paragraph(escape(f"{no}. {q['answer']}"), body_style))
            flow.append(Paragraph(escape(
                f"【解析】{q.get('analysis') or '略'}　【知识点】{q.get('knowledge_name', '')}"
                f"　【难度】{q.get('difficulty', '')}"), ans_style))
            flow.append(Spacer(1, 2))
    doc.build(flow)
    return out_path


def safe_filename(title: str, ext: str) -> str:
    clean = re.sub(r"[\\/:*?\"<>|\s]+", "_", title).strip("_")[:40]
    return f"{clean}_{datetime.now().strftime('%Y%m%d%H%M%S')}.{ext}"
