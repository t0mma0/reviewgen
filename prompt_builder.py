"""Build a copy-paste prompt for external LLMs from the generated outline."""
from __future__ import annotations

AI_MODELS = [
    {"id": "chatgpt", "name": "ChatGPT", "url": "https://chatgpt.com/", "note": "支持上传 PDF/图片，适合通用整理"},
    {"id": "claude", "name": "Claude", "url": "https://claude.ai/", "note": "长文档阅读强，支持 PDF/图片"},
    {"id": "gemini", "name": "Gemini", "url": "https://gemini.google.com/", "note": "支持 PDF/图片/文档"},
    {"id": "deepseek", "name": "DeepSeek", "url": "https://chat.deepseek.com/", "note": "中文理科整理，支持文档上传"},
    {"id": "kimi", "name": "Kimi", "url": "https://kimi.com/", "note": "长文本，支持 PDF/PPT/Word"},
    {"id": "doubao", "name": "豆包", "url": "https://www.doubao.com/chat/", "note": "中文对话，支持文档上传"},
    {"id": "qwen", "name": "通义千问", "url": "https://tongyi.aliyun.com/qianwen/", "note": "支持文档上传与长文阅读"},
    {"id": "yiyan", "name": "文心一言", "url": "https://yiyan.baidu.com/", "note": "支持文档上传"},
]

SCENES = {
    "quick": {"label": "期末速览", "desc": "时间紧，只保留高频考点、公式和易错点。",
              "prompt": "我时间比较紧，只需要能快速过一遍的高频考点、核心公式和易错点，次要内容可以压缩。"},
    "system": {"label": "系统复习", "desc": "按章节完整梳理，保留推导、实验和例题。",
               "prompt": "我要系统复习，请按章节完整梳理，保留必要的推导、实验步骤和典型例题。"},
    "recite": {"label": "考前背诵", "desc": "短句、对比表、口诀，适合直接背。",
               "prompt": "我主要用于考前背诵，请尽量用短句、对比表和记忆口诀，减少长段落。"},
    "self": {"label": "补课自学", "desc": "从零讲清概念，补充背景和例子。",
             "prompt": "我是在补课自学，请把概念讲清楚，必要时补充背景、直观解释和小例子。"},
}
SCOPES = {
    "all": {"label": "全部页面", "desc": "覆盖整份课件，不遗漏章节。",
            "prompt": "请覆盖全部页面和章节，不要只挑几页。"},
    "key": {"label": "重点章节", "desc": "优先整理标重点/考点/注意的内容。",
            "prompt": "请优先整理标有“重点/考点/注意/掌握”的内容，其余页面用一两句话带过。"},
    "weak": {"label": "薄弱章节", "desc": "只展开你指定的薄弱章节。",
             "prompt": "请重点展开我在“特殊要求”里列出的薄弱章节，其余章节只给一句话摘要。"},
}
DETAILS = {
    "outline": {"label": "提纲式", "desc": "只列框架和关键词，不展开。",
                "prompt": "只要两级提纲和关键词，不要展开解释。"},
    "standard": {"label": "标准", "desc": "每章核心概念+公式+注意点。",
                 "prompt": "每章按“核心概念—公式/方法—易错点/注意”展开，每个知识点 2~4 句。"},
    "page": {"label": "逐页详细", "desc": "按 PPT 页序整理，方便对照原课件。",
             "prompt": "请按 PPT 页序整理，每页一条，保留页码，方便我对照原课件。"},
}
EXPANDS = {
    "strict": {"label": "严格按 PPT", "desc": "不补充课件之外的内容。",
               "prompt": "严格只使用课件原文，不补充课件之外的内容；不确定的地方宁可省略。"},
    "moderate": {"label": "适度补充", "desc": "补充必要背景和易混点，并标注。",
                 "prompt": "可以补充必要的背景和易混点，但必须用【补充】标出，不能把补充内容混进原文。"},
    "deep": {"label": "深度拓展", "desc": "补充原理、例题、考点和记忆方法。",
             "prompt": "可以补充原理、例题、考点和记忆方法，用【拓展】标出；不要偏离这门课的范围。"},
}
STRUCTURES = {
    "chapters": {"label": "分章知识点", "desc": "章节框架 + 知识点 + 术语/公式。",
                 "prompt": "主体按章节输出知识点，最后附关键术语表和公式速查。"},
    "terms": {"label": "术语 + 公式表", "desc": "以术语表和公式表为主。",
              "prompt": "先给章节框架，再以“术语表 + 公式表”为主体，每个术语/公式配一句解释。"},
    "quiz": {"label": "知识点 + 自测题", "desc": "每章配题，最后给答案。",
             "prompt": "每章知识点后附 2~3 道自测题，最后集中给出答案和解析。"},
    "map": {"label": "思维导图大纲", "desc": "缩进列表，适合画导图。",
            "prompt": "用缩进列表输出思维导图式大纲，每个分支配 1~2 句解释，方便我直接画成导图。"},
}
LENGTHS = {
    "short": {"label": "1~2 页", "desc": "只留最核心内容。",
              "prompt": "目标篇幅约 1~2 页 A4，只保留最核心的内容。"},
    "medium": {"label": "3~5 页", "desc": "标准复习资料。",
               "prompt": "目标篇幅约 3~5 页 A4，兼顾完整和精炼。"},
    "long": {"label": "6 页以上", "desc": "完整详细，适合系统学。",
             "prompt": "目标篇幅 6 页以上，尽量完整详细，但不要重复凑字数。"},
}
DEFAULT_PROMPT_OPTIONS = {
    "scene": "quick",
    "scope": "all",
    "detail": "standard",
    "expand": "moderate",
    "structure": "chapters",
    "length": "medium",
    "model": "chatgpt",
    "extra": "",
}
VALID = {
    "scene": set(SCENES), "scope": set(SCOPES), "detail": set(DETAILS),
    "expand": set(EXPANDS), "structure": set(STRUCTURES), "length": set(LENGTHS),
    "model": {m["id"] for m in AI_MODELS},
}


def normalize_options(raw: dict | None) -> dict:
    opts = dict(DEFAULT_PROMPT_OPTIONS)
    for key, allowed in VALID.items():
        value = (raw or {}).get(key)
        if value in allowed:
            opts[key] = value
    extra = ((raw or {}).get("extra") or "").strip()
    opts["extra"] = extra[:500]
    return opts


def build_prompt(result: dict, options: dict) -> str:
    meta = result.get("meta", {})
    course = result.get("title", "这门课")
    pages = meta.get("pages", 0)
    kind = "PPT" if meta.get("kind") == "pptx" else "PDF"
    scene = SCENES[options["scene"]]
    scope = SCOPES[options["scope"]]
    detail = DETAILS[options["detail"]]
    expand = EXPANDS[options["expand"]]
    structure = STRUCTURES[options["structure"]]
    length = LENGTHS[options["length"]]
    extra = options.get("extra") or "无"

    return f"""你是一位熟悉《{course}》的课程助教，擅长把课件整理成适合期末复习的知识点。我会同时上传一份共 {pages} 页的 {kind} 课件，请先读取文件内容，再按下面的要求整理。

【我的需求】
- 使用场景：{scene["label"]}。{scene["prompt"]}
- 内容范围：{scope["label"]}。{scope["prompt"]}
- 详细程度：{detail["label"]}。{detail["prompt"]}
- 知识拓展：{expand["label"]}。{expand["prompt"]}
- 输出结构：{structure["label"]}。{structure["prompt"]}
- 目标篇幅：{length["label"]}。{length["prompt"]}
- 特殊要求：{extra}

【整理要求】
1. 先浏览全部页面，按“第 X 章 / 实验 X / 一、”等标题建立章节框架；没有明确标题时，按内容主题归并，不要照抄目录。
2. 每个知识点写清楚“是什么、为什么、怎么用”；公式要给出适用条件、符号含义和单位。
3. 保留课件中的术语、符号、单位、公式和关键数字；公式用 LaTeX 表示，单位保持统一。
4. 区分课件原文与补充内容：补充内容必须标【补充】或【拓展】，不确定的内容不要编造。
5. 实验类内容按“实验目的—电路/原理—步骤—数据处理—误差分析”整理；计算类内容给出公式、代入过程和结果单位。
6. 删除页眉、页脚、页码和重复内容；遇到纯图片页，用一两句话概括图中关键信息，不要写“如图所示”这类空话。
7. 用 Markdown 输出：一级标题是章节，二级标题是知识点，尽量用短句和项目符号；对比和参数用表格。
8. 最后附上“关键术语表”“公式速查”{('“自测题与答案”' if options["structure"] == "quiz" else "“考前自检清单”")}。
9. 直接输出正文，不要写“好的/以下是”等客套话；不要省略章节，也不要把同一内容重复多遍。
10. 如果你无法读取我上传的文件，请先明确告诉我“文件未读取成功”，不要根据文件名猜测内容。

现在开始整理。"""


def option_groups() -> list[dict]:
    return [
        {"key": "scene", "title": "使用场景", "options": SCENES},
        {"key": "scope", "title": "内容范围", "options": SCOPES},
        {"key": "detail", "title": "详细程度", "options": DETAILS},
        {"key": "expand", "title": "知识拓展", "options": EXPANDS},
        {"key": "structure", "title": "输出结构", "options": STRUCTURES},
        {"key": "length", "title": "目标篇幅", "options": LENGTHS},
    ]
