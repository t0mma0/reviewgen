"""Export a generated outline as DOCX or Markdown."""
from __future__ import annotations

import threading
from functools import wraps
from pathlib import Path

from PIL import Image
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

INK = RGBColor(0x22, 0x25, 0x22)
MUTED = RGBColor(0x66, 0x66, 0x66)
NAVY = RGBColor(0x1F, 0x3B, 0x63)
ACCENT = RGBColor(0x8A, 0x3F, 0x06)

G = {
    "body": 10.5,
    "line": 1.35,
    "margin": 2.0,
    "head1": 14,
    "head2": 10.8,
    "title": 20,
    "accent": NAVY,
    "bw": False,
}
_EXPORT_LOCK = threading.Lock()


def _serialized(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        with _EXPORT_LOCK:
            return fn(*args, **kwargs)
    return wrapper

OPTION_TEXT = {
    "coverage": {"full": "完整版", "brief": "精简版"},
    "depth": {"normal": "普通", "deep": "深度"},
    "layout": {"compact": "紧凑", "loose": "松散"},
    "color": {"color": "彩色", "bw": "黑白"},
    "media": {"text": "纯文本", "rich": "图文并茂"},
}


def _configure(options: dict | None) -> None:
    opts = options or {}
    compact = opts.get("layout", "compact") != "loose"
    bw = opts.get("color", "color") == "bw"
    G["body"] = 9.5 if compact else 11
    G["line"] = 1.22 if compact else 1.5
    G["margin"] = 1.6 if compact else 2.0
    G["head1"] = 13 if compact else 15
    G["head2"] = 10.5 if compact else 12
    G["title"] = 17 if compact else 20
    G["accent"] = INK if bw else NAVY
    G["bw"] = bw


def _font(run, size=None, bold=False, color=INK, east="宋体"):
    run.font.size = Pt(size or G["body"])
    run.font.bold = bold
    run.font.name = "Times New Roman"
    run.font.color.rgb = color
    rPr = run._r.get_or_add_rPr()
    rf = rPr.find(qn("w:rFonts"))
    if rf is None:
        rf = OxmlElement("w:rFonts")
        rPr.append(rf)
    rf.set(qn("w:eastAsia"), east)


def _para(doc, text="", size=None, bold=False, color=INK, before=0, after=2, align=None):
    p = doc.add_paragraph()
    pf = p.paragraph_format
    pf.space_before = Pt(before)
    pf.space_after = Pt(after)
    pf.line_spacing = G["line"]
    if align is not None:
        pf.alignment = align
    if text:
        _font(p.add_run(text), size, bold, color)
    return p


def _heading(doc, text, level=1):
    p = doc.add_paragraph()
    pf = p.paragraph_format
    pf.space_before = Pt(10 if level == 1 else 6)
    pf.space_after = Pt(3)
    pf.keep_with_next = True
    _font(p.add_run(text), G["head1"] if level == 1 else G["head2"], True, G["accent"])
    if level == 1:
        pPr = p._p.get_or_add_pPr()
        pBdr = OxmlElement("w:pBdr")
        bottom = OxmlElement("w:bottom")
        bottom.set(qn("w:val"), "single"); bottom.set(qn("w:sz"), "6")
        bottom.set(qn("w:space"), "1"); bottom.set(qn("w:color"), "999999")
        pBdr.append(bottom); pPr.append(pBdr)
    return p


def _bullet(doc, text, size=None):
    p = doc.add_paragraph()
    pf = p.paragraph_format
    pf.left_indent = Cm(0.6)
    pf.first_line_indent = Cm(-0.3)
    pf.space_before = Pt(0)
    pf.space_after = Pt(1.2 if G["body"] < 10 else 1.8)
    pf.line_spacing = G["line"]
    _font(p.add_run("• "), size or G["body"], False, G["accent"])
    _font(p.add_run(text), size or G["body"], False, INK)


def _prepare_image(path: Path, bw: bool) -> Path:
    if not bw:
        return path
    target = path.with_name(path.stem + "_bw.png")
    if not target.exists():
        try:
            Image.open(path).convert("L").save(target)
        except Exception:
            return path
    return target


@_serialized
def to_docx(result: dict, path: str | Path, media_root: str | Path | None = None) -> Path:
    _configure(result.get("options"))
    doc = Document()
    sec = doc.sections[0]
    sec.page_width = Cm(21)
    sec.page_height = Cm(29.7)
    sec.left_margin = Cm(G["margin"])
    sec.right_margin = Cm(G["margin"])
    sec.top_margin = Cm(G["margin"] - 0.3)
    sec.bottom_margin = Cm(G["margin"] - 0.2)

    style = doc.styles["Normal"]
    style.font.name = "Times New Roman"
    style.font.size = Pt(G["body"])
    rPr = style.element.get_or_add_rPr()
    rf = rPr.find(qn("w:rFonts"))
    if rf is None:
        rf = OxmlElement("w:rFonts"); rPr.append(rf)
    rf.set(qn("w:eastAsia"), "宋体")

    _para(doc, result.get("title", "复习知识点"), G["title"], True, G["accent"], 0, 4)
    meta = result.get("meta", {})
    _para(
        doc,
        f"来源：{meta.get('source', '')}　|　页数：{meta.get('pages', 0)}　|　"
        f"章节：{meta.get('sections', 0)}　|　知识点：{meta.get('points', 0)}　|　"
        f"术语：{meta.get('terms', 0)}　|　公式：{meta.get('formulas', 0)}",
        8.5, False, MUTED, 0, 4,
    )
    opts = result.get("options") or {}
    labels = [OPTION_TEXT[k].get(opts.get(k, ""), "") for k in OPTION_TEXT]
    _para(doc, "生成设置：" + " · ".join(x for x in labels if x), 8.5, False, MUTED, 0, 8)

    _heading(doc, "内容概览")
    _para(doc, result.get("overview", ""), G["body"], False, INK, 0, 4)
    if result.get("media_note"):
        _para(doc, result["media_note"], 8.5, False, MUTED, 0, 6)

    media_root = Path(media_root) if media_root else None
    media_key = meta.get("media_key", "")

    for si, section in enumerate(result.get("sections", []), start=1):
        _heading(doc, f"{si:02d}  {section.get('title', '')}")
        for slide in section.get("slides", []):
            if slide.get("title") and slide["title"].replace(" ", "") != section.get("title", "").replace(" ", ""):
                _para(doc, slide["title"], G["body"] + 0.3, True, INK, 2, 1)
            for point in slide.get("points", []):
                _bullet(doc, point)
            if (result.get("options") or {}).get("media") == "rich" and media_root and media_key:
                for img in slide.get("images", []):
                    img_path = media_root / media_key / img.get("file", "")
                    if img_path.exists():
                        try:
                            p = doc.add_paragraph()
                            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                            p.paragraph_format.space_before = Pt(2)
                            p.paragraph_format.space_after = Pt(3)
                            p.add_run().add_picture(str(_prepare_image(img_path, G["bw"])), width=Cm(11 if G["body"] < 10 else 13))
                        except Exception:
                            pass
        for note in section.get("insights", []):
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.4)
            p.paragraph_format.space_before = Pt(2)
            p.paragraph_format.space_after = Pt(1)
            p.paragraph_format.line_spacing = G["line"]
            _font(p.add_run("考点延伸  "), G["body"] - 0.5, True, G["accent"])
            _font(p.add_run(note), G["body"] - 0.5, False, INK)

    terms = result.get("terms", [])
    if terms:
        _heading(doc, "关键术语")
        table = doc.add_table(rows=1, cols=2)
        table.style = "Table Grid"
        table.autofit = False
        widths = (Cm(4.2), Cm(21 - G["margin"] * 2 - 4.2))
        for i, w in enumerate(widths):
            table.columns[i].width = w
        hdr = table.rows[0].cells
        for i, text in enumerate(("术语", "解释")):
            hdr[i].text = ""
            _font(hdr[i].paragraphs[0].add_run(text), 9, True)
            shd = OxmlElement("w:shd"); shd.set(qn("w:val"), "clear")
            shd.set(qn("w:fill"), "EFEFEF" if G["bw"] else "E8EEF6")
            hdr[i]._tc.get_or_add_tcPr().append(shd)
        for term, definition in terms:
            cells = table.add_row().cells
            cells[0].text = ""
            cells[1].text = ""
            _font(cells[0].paragraphs[0].add_run(str(term)), 9, True)
            _font(cells[1].paragraphs[0].add_run(str(definition)), 9)
        _para(doc, "", 4, after=0)

    formulas = result.get("formulas", [])
    if formulas:
        _heading(doc, "公式速查")
        for expr, _ in formulas:
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.line_spacing = G["line"]
            _font(p.add_run(expr), G["body"], False, INK if G["bw"] else ACCENT)

    tips = result.get("tips", [])
    if tips:
        _heading(doc, "考前提醒")
        for tip in tips:
            _bullet(doc, tip)

    _para(doc, "", 4)
    _para(doc, "由「温故 ReviewGen」根据上传课件自动整理，请结合原课件核对公式、图表与实验步骤。", 8, False, MUTED)

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    return path


def to_markdown(result: dict) -> str:
    meta = result.get("meta", {})
    opts = result.get("options") or {}
    labels = [OPTION_TEXT[k].get(opts.get(k, ""), "") for k in OPTION_TEXT]
    lines = [f"# {result.get('title', '复习知识点')}", ""]
    lines.append(
        f"> 来源：{meta.get('source', '')} ｜ 页数：{meta.get('pages', 0)} ｜ "
        f"章节：{meta.get('sections', 0)} ｜ 知识点：{meta.get('points', 0)} ｜ "
        f"术语：{meta.get('terms', 0)} ｜ 公式：{meta.get('formulas', 0)}"
    )
    if any(labels):
        lines.append(f"> 生成设置：{' · '.join(x for x in labels if x)}")
    lines += ["", "## 内容概览", "", result.get("overview", ""), ""]
    for si, section in enumerate(result.get("sections", []), start=1):
        lines += [f"## {si:02d} {section.get('title', '')}", ""]
        for slide in section.get("slides", []):
            if slide.get("title") and slide["title"].replace(" ", "") != section.get("title", "").replace(" ", ""):
                lines += [f"### {slide['title']}", ""]
            for point in slide.get("points", []):
                lines.append(f"- {point}")
            lines.append("")
        for note in section.get("insights", []):
            lines.append(f"> **考点延伸：** {note}")
        if section.get("insights"):
            lines.append("")
    terms = result.get("terms", [])
    if terms:
        lines += ["## 关键术语", "", "| 术语 | 解释 |", "| --- | --- |"]
        for term, definition in terms:
            lines.append(f"| {term} | {definition} |")
        lines.append("")
    formulas = result.get("formulas", [])
    if formulas:
        lines += ["## 公式速查", ""]
        for expr, _ in formulas:
            lines.append(f"- `{expr}`")
        lines.append("")
    tips = result.get("tips", [])
    if tips:
        lines += ["## 考前提醒", ""]
        for tip in tips:
            lines.append(f"- {tip}")
        lines.append("")
    lines.append("> 由「温故 ReviewGen」自动整理，请结合原课件核对。")
    return "\n".join(lines)
