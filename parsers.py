"""Extract slide/page content from .pptx and .pdf files."""
from __future__ import annotations

import hashlib
import io
import re
from pathlib import Path

import pymupdf
from PIL import Image
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

MAX_IMAGES = 30


def clean_text(value: str) -> str:
    value = (value or "").replace("\u00a0", " ").replace("\u3000", " ")
    value = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", value)
    value = re.sub(r"[ \t]+", " ", value)
    return value.strip()


def _iter_shapes(shapes):
    for shape in shapes:
        yield shape
        if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
            yield from _iter_shapes(shape.shapes)


def _save_picture(blob: bytes, ext: str, media_dir: Path, fname_base: str) -> str | None:
    """Save a reasonably sized copy of an embedded picture; return file name."""
    try:
        im = Image.open(io.BytesIO(blob))
        im.thumbnail((1200, 1200))
        ext = (ext or "png").lower().replace("jpeg", "jpg")
        if ext not in {"png", "jpg", "gif", "bmp", "webp"}:
            ext = "png"
        if ext in {"jpg", "bmp"}:
            im = im.convert("RGB")
            name = f"{fname_base}.jpg"
        else:
            name = f"{fname_base}.png"
            if im.mode not in {"RGB", "RGBA"}:
                im = im.convert("RGBA")
        im.save(media_dir / name)
        return name
    except Exception:
        return None


def parse_pptx(path: str | Path, media_dir: Path | None = None) -> dict:
    prs = Presentation(str(path))
    slides = []
    for idx, slide in enumerate(prs.slides, start=1):
        title = ""
        try:
            if slide.shapes.title is not None and slide.shapes.title.has_text_frame:
                title = clean_text(slide.shapes.title.text)
        except Exception:
            title = ""

        lines, tables, images = [], [], []
        seen_images = set()
        for shape in _iter_shapes(slide.shapes):
            if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
                if media_dir is None or len(images) >= MAX_IMAGES:
                    continue
                try:
                    blob = shape.image.blob
                    ext = shape.image.ext
                    digest = hashlib.sha1(blob).hexdigest()[:10]
                    if digest in seen_images:
                        continue
                    seen_images.add(digest)
                    name = _save_picture(blob, ext, media_dir, f"s{idx:02d}_{digest}")
                    if name:
                        images.append({"file": name, "w": int(shape.width), "h": int(shape.height)})
                except Exception:
                    continue
            if getattr(shape, "has_text_frame", False):
                for para in shape.text_frame.paragraphs:
                    text = clean_text("".join(run.text for run in para.runs))
                    if not text:
                        text = clean_text(para.text)
                    if text:
                        lines.append(text)
            if getattr(shape, "has_table", False):
                rows = []
                for row in shape.table.rows:
                    cells = [clean_text(c.text) for c in row.cells]
                    if any(cells):
                        rows.append(cells)
                        lines.append(" | ".join(c for c in cells if c))
                if rows:
                    tables.append(rows)

        if not title:
            title = next((ln for ln in lines if len(ln) <= 48), f"第 {idx} 页")
            if title in lines:
                lines.remove(title)

        slides.append({
            "index": idx,
            "title": title,
            "lines": lines,
            "tables": tables,
            "images": images,
            "has_images": bool(images),
        })
    return {
        "kind": "pptx",
        "page_count": len(slides),
        "slides": slides,
        "filename": Path(path).name,
    }


def _merge_pdf_fragments(lines: list[str]) -> list[str]:
    """Join a wrapped line with the next line only when it is clearly a continuation."""
    out: list[str] = []
    new_item = re.compile(r"^([（(]?\d+[）).、]|[一二三四五六七八九十]+\s*[、.]|[•·●▪◆■□◦○]|第\s*\d+\s*[章节页])")
    head_end = (
        "测量", "分类", "特点", "方法", "定义", "概述", "内容", "要求", "注意", "步骤",
        "原理", "作用", "结论", "仪器", "系统", "电路", "实验", "模型", "曲线",
    )
    cont_end = (
        "将", "的", "和", "与", "或", "及", "在", "为", "是", "包括", "如", "即", "使", "对",
        "由", "当", "把", "被", "所", "可", "能", "有", "中", "上", "下", "内", "外", "时",
        "后", "前", "量", "值", "数", "率", "度", "法", "器", "计", "分", "类", "电", "压",
        "流", "阻", "容", "感", "期", "位", "，", "、", "（", "(", "/", "×", "·", "=",
    )
    for line in lines:
        if out:
            prev = out[-1]
            no_end = not re.search(r"[。；！？;!?：:]$", prev)
            if (
                no_end
                and not prev.endswith(head_end)
                and (prev.endswith(cont_end) or len(prev) <= 7)
                and not new_item.match(line)
                and len(prev) + len(line) <= 180
            ):
                out[-1] = prev + line
                continue
        out.append(line)
    return out


def parse_pdf(path: str | Path, media_dir: Path | None = None) -> dict:
    doc = pymupdf.open(str(path))
    slides = []
    image_budget = 16
    for idx, page in enumerate(doc, start=1):
        blocks = page.get_text("blocks")
        blocks = sorted(blocks, key=lambda b: (round(b[1], 1), b[0]))
        lines = []
        for block in blocks:
            for line in block[4].splitlines():
                line = clean_text(line)
                if line:
                    lines.append(line)

        lines = _merge_pdf_fragments(lines)

        title = next((ln for ln in lines if 3 <= len(ln) <= 48), f"第 {idx} 页")
        if title in lines:
            lines.remove(title)

        images = []
        has_images = bool(page.get_images(full=True))
        if media_dir is not None and has_images and image_budget > 0:
            try:
                pix = page.get_pixmap(dpi=95)
                name = f"p{idx:03d}.jpg"
                pix.save(media_dir / name, jpg_quality=82)
                images.append({"file": name, "w": pix.width, "h": pix.height})
                image_budget -= 1
            except Exception:
                pass

        slides.append({
            "index": idx,
            "title": title,
            "lines": lines,
            "tables": [],
            "images": images,
            "has_images": has_images,
        })

    return {
        "kind": "pdf",
        "page_count": len(slides),
        "slides": slides,
        "filename": Path(path).name,
    }


def parse_file(path: str | Path, media_dir: str | Path | None = None) -> dict:
    media_path = Path(media_dir) if media_dir else None
    if media_path is not None:
        media_path.mkdir(parents=True, exist_ok=True)
    suffix = Path(path).suffix.lower()
    if suffix == ".pptx":
        return parse_pptx(path, media_path)
    if suffix == ".pdf":
        return parse_pdf(path, media_path)
    raise ValueError("只支持 .pptx 或 .pdf 文件")
