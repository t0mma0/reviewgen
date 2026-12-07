"""Turn extracted slides into a compact, exam-oriented review outline."""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from typing import Iterable

from parsers import parse_file

TOP_RE = re.compile(
    r"^(第\s*[一二三四五六七八九十百零\d]+\s*[章节讲部分]"
    r"|实验\s*[一二三四五六七八九十\d]+"
    r"|[一二三四五六七八九十]+\s*[、.]"
    r"|模块\s*[一二三四五六七八九十\d]+)"
)
SKIP_TITLES = {"谢谢", "谢谢观看", "感谢观看", "感谢", "目录", "contents", "主要内容", "内容提要"}
BAD_TERMS = {
    "我们", "他们", "大家", "因此", "所以", "但是", "如果", "由于", "其中", "这个", "这种",
    "这样", "可以", "需要", "应该", "主要", "一般", "通常", "例如", "比如", "如图", "如表",
    "注意", "结论", "特点", "作用", "方法", "步骤", "原理", "定义",
}
TIP_WORDS = ("注意", "必须", "不能", "不得", "应", "记住", "结论", "关键", "重点", "公式", "条件", "严禁")
DEFAULT_OPTIONS = {
    "coverage": "brief",
    "depth": "normal",
    "layout": "compact",
    "color": "color",
    "media": "text",
}
VALID_OPTIONS = {
    "coverage": {"full", "brief"},
    "depth": {"normal", "deep"},
    "layout": {"compact", "loose"},
    "color": {"color", "bw"},
    "media": {"text", "rich"},
}
KEY_WORDS = ("定义", "是指", "公式", "注意", "必须", "步骤", "原理", "特点", "分类", "条件", "结论", "实验")
DEEP_RULES = [
    (("示波器", "触发", "探头", "耦合", "峰峰值"),
     "示波器题常把“读数”和“旋钮”放在一起考：先确认探头倍率、耦合方式，再读格数×V/div；交流测量注意峰峰值与有效值换算。"),
    (("万用表", "表头", "3½", "位数", "插孔"),
     "万用表题常考插孔与量程：测电压并联、测电流串联、测电阻必须断电；3½ 位最大显示 1999。"),
    (("二极管", "PN结", "伏安", "击穿", "单向导电"),
     "二极管复习抓三点：单向导电、Si/Ge 门坎与导通压降、正向动态电阻小/反向电阻大。"),
    (("一阶", "RC", "时间常数", "过渡", "零状态", "零输入"),
     "一阶电路用三要素法：初始值、稳态值、τ=RC；t=τ 对应 63.2%/36.8%，5τ 后工程上认为稳定。"),
    (("功放", "LM386", "效率", "通频带", "信噪比", "调整率"),
     "功放计算先分清 Uo 是有效值还是峰峰值：Po=Uo²/RL，PE=VccIdc，η=Po/PE；BW 在 0.707Uomax 处测量。"),
    (("电阻", "色环", "电容", "104"), 
     "元件读数题先定单位：色环最后一位是倍率/误差；电容 104=0.1μF，电解电容注意极性与耐压。"),
    (("误差", "有效值", "峰峰值", "dB"),
     "电压题先分清峰值、峰峰值、有效值；dB 电压比用 20lg，功率比用 10lg。"),
]


def normalize_options(raw: dict | None) -> dict:
    opts = dict(DEFAULT_OPTIONS)
    for key, allowed in VALID_OPTIONS.items():
        value = (raw or {}).get(key)
        if value in allowed:
            opts[key] = value
    return opts


def _score_point(point: str) -> int:
    score = 0
    if "=" in point or "≈" in point:
        score += 3
    if any(w in point for w in KEY_WORDS):
        score += 2
    if 20 <= len(point) <= 100:
        score += 1
    return score


def _brief_section(section: dict) -> dict | None:
    slides = section.get("slides", [])
    if not slides:
        return None
    ranked = sorted(
        enumerate(slides),
        key=lambda item: (sum(_score_point(p) for p in item[1].get("points", [])), item[0]),
        reverse=True,
    )
    keep = {idx for idx, _ in ranked[:7]}
    kept = []
    for idx, slide in enumerate(slides):
        if idx not in keep:
            continue
        points = slide.get("points", [])
        original = list(points)
        picked = sorted(range(len(points)), key=lambda i: _score_point(points[i]), reverse=True)[:5]
        picked = sorted(picked)
        new_points = [original[i] for i in picked]
        if new_points:
            kept.append({"title": slide.get("title", ""), "points": new_points, "images": slide.get("images", [])})
    if not kept:
        return None
    return {"title": section["title"], "slides": kept, "points": [p for s in kept for p in s["points"]][:24]}


def _deep_insights(section: dict) -> list[str]:
    text = "".join(section.get("points", []))
    insights = []
    for keywords, note in DEEP_RULES:
        if any(k in text for k in keywords):
            insights.append(note)
        if len(insights) >= 2:
            break
    if any("=" in p for p in section.get("points", [])):
        insights.append("本节公式建议按“适用条件—符号含义—单位”整理，计算题先写公式再代入数据。")
    if any(w in text for w in ("注意", "必须", "不能", "不得")):
        insights.append("带“注意/必须/不能”的句子最容易出判断、简答题，建议按原句记忆。")
    if "实验" in section.get("title", "") or any("步骤" in p for p in section.get("points", [])):
        insights.append("实验类内容按“目的—电路—步骤—数据—误差”五段复习，答题时先写依据再写操作。")
    return _dedupe(insights)[:3]


def norm(text: str) -> str:
    return re.sub(r"[\s，。；：、！？,.;:!?（）()\[\]【】“”\"'·•\-—_=]+", "", text).lower()


def clean_title(text: str) -> str:
    text = re.sub(r"^[\s•·●▪◆■□◦○\-–—\d.、]+", "", text or "").strip()
    text = text.replace("_", " ")
    text = re.sub(r"^[一二三四五六七八九十]+\s*[、.]\s*", "", text).strip()
    text = re.sub(r"[（(]\s*续\s*[)）]$", "", text).strip()
    return text[:60] or "未命名部分"


def _is_page_no(line: str) -> bool:
    return bool(re.fullmatch(r"[-—–\s]*\d{1,3}[-—–\s]*", line)) or bool(
        re.fullmatch(r"第\s*\d+\s*页(\s*/\s*共\s*\d+\s*页)?", line)
    )


def _looks_like_point(line: str, title: str) -> bool:
    line = line.strip()
    if len(line) < 3:
        return False
    if line == title or _is_page_no(line):
        return False
    if re.fullmatch(r"[•·●▪◆■□◦○\-–—\d.、()（）]+", line):
        return False
    if line.lower() in {"contents", "content"}:
        return False
    return True


def _split_long(line: str, limit: int = 110) -> list[str]:
    if len(line) <= limit:
        return [line]
    parts = re.split(r"(?<=[；。！？;!?])", line)
    out, buf = [], ""
    for part in parts:
        if not part:
            continue
        if len(buf) + len(part) <= limit:
            buf += part
        else:
            if buf:
                out.append(buf)
            buf = part
    if buf:
        out.append(buf)
    return [p for p in out if p.strip()]


def _dedupe(items: Iterable[str]) -> list[str]:
    seen, out = set(), []
    for item in items:
        key = norm(item)
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(item.strip())
    return out


def _extract_terms_from_text(text: str) -> list[list[str]]:
    patterns = [
        re.compile(r"^(.{2,16}?)[：:](.{4,90})$"),
        re.compile(r"^(.{2,16}?)(?:是指|是|指|称为|叫做|定义为|即)(.{4,90})$"),
    ]
    sentences = re.split(r"[。；！？;!?\n]", text)
    terms, seen = [], set()
    for sentence in sentences:
        sentence = sentence.strip(" •·●▪◆■□◦○-—\uf0b7")
        if len(sentence) < 6:
            continue
        for pat in patterns:
            m = pat.match(sentence)
            if not m:
                continue
            term, definition = m.group(1).strip(" ：:，,。；;"), m.group(2).strip("。；; ")
            if "是" in term:
                head, tail = term.split("是", 1)
                if len(head.strip()) >= 2 and tail.strip():
                    term = head.strip()
                    definition = tail.strip() + "：" + definition
            if not (2 <= len(term) <= 14 and 4 <= len(definition) <= 90):
                continue
            if term in BAD_TERMS or any(ch.isdigit() for ch in term):
                continue
            if re.search(r"[：:，,；;、]", term):
                continue
            if any(x in term for x in ("如图", "如表", "例如", "其中", "这种", "一个")):
                continue
            key = norm(term)
            if key in seen:
                continue
            seen.add(key)
            terms.append([term, definition])
            break
    return terms[:26]


def _extract_formulas_from_text(text: str) -> list[list[str]]:
    pattern = re.compile(r"([A-Za-zτφηΩμΔ][A-Za-z0-9_（）()/·×+\-.\s]{0,24}\s*=\s*[^，。；\n]{1,45})")
    out, seen = [], set()
    for m in pattern.finditer(text):
        expr = re.sub(r"\s+", " ", m.group(1)).strip(" ，。；;")
        if not (4 <= len(expr) <= 70):
            continue
        lhs = expr.split("=")[0].strip()
        if re.fullmatch(r"(pF|nF|μF|mF|F|mV|V|kV|mA|A|Ω|kΩ|MΩ|Hz|kHz|MHz|ms|μs|ns|s)", lhs):
            continue
        if len(re.findall(r"[\u4e00-\u9fff]", expr)) > 10:
            continue
        key = norm(expr)
        if not key or key in seen:
            continue
        seen.add(key)
        out.append([expr, ""])
    return out[:24]


def _extract_terms(points: list[str]) -> list[list[str]]:
    patterns = [
        re.compile(r"^(.{2,16}?)(?:是指|是|指|称为|叫做|定义为|即)(.{4,90})$"),
        re.compile(r"^(.{2,16}?)[：:](.{4,90})$"),
    ]
    terms, seen = [], set()
    for point in points:
        text = point.strip("。；; ")
        for pat in patterns:
            m = pat.match(text)
            if not m:
                continue
            term, definition = m.group(1).strip(" ：:，,。；;"), m.group(2).strip("。；; ")
            if not (2 <= len(term) <= 14 and 4 <= len(definition) <= 90):
                continue
            if term in BAD_TERMS or any(ch.isdigit() for ch in term):
                continue
            key = norm(term)
            if key in seen:
                continue
            seen.add(key)
            terms.append([term, definition])
            break
    return terms[:26]


def _is_formula(line: str) -> bool:
    line = line.strip()
    if not (3 <= len(line) <= 100):
        return False
    if "=" not in line and "≈" not in line and "∝" not in line:
        return False
    latin = len(re.findall(r"[A-Za-zΑ-ωτφηΩμΔ]", line))
    chinese = len(re.findall(r"[\u4e00-\u9fff]", line))
    return latin >= 2 and latin >= chinese * 0.2


def _extract_formulas(points: list[str]) -> list[list[str]]:
    out, seen = [], set()
    for point in points:
        if not _is_formula(point):
            continue
        key = norm(point)
        if key in seen:
            continue
        seen.add(key)
        out.append([point.strip("。；; "), ""])
    return out[:24]


def _build_slide_points(slide: dict, repeated: set[str], title: str) -> list[str]:
    points = []
    for line in slide["lines"]:
        line = re.sub(r"^[•·●▪◆■□◦○\-\–—\uf0b7]+\s*", "", line).strip()
        if not _looks_like_point(line, title):
            continue
        if norm(line) in repeated:
            continue
        points.extend(_split_long(line))
    points = _dedupe(points)
    return points[:30]


def _group_sections(slides: list[dict], repeated: set[str]) -> list[dict]:
    sections, current = [], None
    for slide in slides:
        raw_title = (slide["title"] or "").strip()
        title = clean_title(raw_title)
        if title.lower() in SKIP_TITLES:
            continue
        if TOP_RE.match(raw_title) or current is None:
            if current is not None:
                sections.append(current)
            current = {"title": title, "slides": []}
        points = _build_slide_points(slide, repeated, slide["title"])
        if points:
            current["slides"].append({"title": title, "points": points, "images": slide.get("images", [])})
        elif slide.get("has_images"):
            current["slides"].append({"title": title, "points": ["本页以图示/表格为主，建议对照原课件查看。"], "images": slide.get("images", [])})

    if current is not None:
        sections.append(current)

    # If the PPT has no chapter markers at all, split one huge section into parts.
    if len(sections) == 1 and len(sections[0]["slides"]) > 10:
        chunk = 8
        src = sections[0]["slides"]
        sections = []
        for i in range(0, len(src), chunk):
            part = src[i:i + chunk]
            name = part[0]["title"] if i == 0 else f"{part[0]['title']}（续）"
            sections.append({"title": name, "slides": part})

    return sections


def generate(content: dict, fallback_title: str = "", options: dict | None = None) -> dict:
    opts = normalize_options(options)
    slides = content["slides"]
    all_lines = [ln for s in slides for ln in s["lines"] if ln.strip()]
    counts = Counter(norm(ln) for ln in all_lines)
    threshold = max(3, int(len(slides) * 0.35))
    repeated = {key for key, count in counts.items() if count >= threshold and key}

    sections = _group_sections(slides, repeated)
    sections = [s for s in sections if s["slides"]]

    if opts["coverage"] == "brief":
        briefed = []
        for section in sections:
            item = _brief_section(section)
            if item:
                briefed.append(item)
        sections = briefed
    else:
        for section in sections:
            points = _dedupe([p for sl in section["slides"] for p in sl["points"]])
            section["points"] = points[:60]

    if not sections:
        sections = [{"title": "课件内容", "slides": [], "points": []}]

    # 内容形式：纯文本时去掉图片；图文并茂时保留并统计
    if opts["media"] == "text":
        for section in sections:
            for slide in section["slides"]:
                slide["images"] = []
    image_count = sum(len(slide.get("images", [])) for section in sections for slide in section["slides"])

    if opts["depth"] == "deep":
        for section in sections:
            section["insights"] = _deep_insights(section)

    all_points = _dedupe([p for section in sections for p in section.get("points", [])])
    total = len(all_points)

    raw_text = "\n".join("".join(s["lines"]) for s in slides)
    terms = _extract_terms_from_text(raw_text)
    formulas = _extract_formulas_from_text(raw_text)
    tips = [p for p in all_points if any(w in p for w in TIP_WORDS)]
    tips = _dedupe(tips)[:8]

    title = clean_title(fallback_title or content.get("filename", "").rsplit(".", 1)[0])
    if not title or title.lower() in {"ppt", "pptx", "pdf"}:
        title = "上传课件的复习知识点"

    page_count = content.get("page_count", len(slides))
    scope = "完整版" if opts["coverage"] == "full" else "精简版"
    depth = "深度" if opts["depth"] == "deep" else "普通"
    overview = (
        f"共解析 {page_count} 页课件，按“{scope} · {depth}”整理为 {len(sections)} 个章节、"
        f"{total} 条知识点、{len(terms)} 个关键术语和 {len(formulas)} 条公式。"
        "建议先浏览章节框架，再重点记忆术语与公式，最后用“考前提醒”自测。"
    )
    if total == 0:
        overview = (
            f"共解析 {page_count} 页，但没有提取到足够的文字内容。"
            "这可能是扫描版/图片版课件，建议上传可复制文字的 PDF，或将 PPT 另存为 .pptx 后重试。"
        )

    media_note = ""
    if opts["media"] == "rich" and image_count == 0:
        media_note = "本课件未检测到可提取的图片，已按纯文本呈现。"

    return {
        "title": title,
        "meta": {
            "source": content.get("filename", ""),
            "kind": content.get("kind", ""),
            "pages": page_count,
            "sections": len(sections),
            "points": total,
            "terms": len(terms),
            "formulas": len(formulas),
            "images": image_count,
            "media_key": content.get("media_key", ""),
        },
        "overview": overview,
        "sections": sections,
        "terms": terms,
        "formulas": formulas,
        "tips": tips,
        "options": opts,
        "media_note": media_note,
        "engine": "local",
    }


def generate_from_file(path: str, title: str = "", options: dict | None = None,
                       media_dir: str | Path | None = None) -> dict:
    content = parse_file(path, media_dir=media_dir)
    if media_dir:
        content["media_key"] = Path(media_dir).name
    return generate(content, fallback_title=title, options=options)
