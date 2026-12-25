#!/usr/bin/env python3
"""破万卷 v2.0.0：笔记层引用归属前移。

核心原则：微信随笔里，破折号（—— / --）之前是用户本人原话（own_words），
破折号之后是引用/摘录（quoted_text）。在阶段一逐篇笔记就拆字段并校验，
从数据结构上消灭把引用当成用户本人经历的混淆（如类〔039〕错误）。

只用标准库。
"""

from __future__ import annotations

import re

DASH_SPLIT_RE = re.compile(r"\s*(?:——|--|—{2,}|－{2,})\s*")
PURE_QUOTE_LEAD_RE = re.compile(r"^(?:转发|摘录|引用|书摘|原文|转自)[：:]")
VALID_SPEAKERS = ("self", "quote", "mixed", "external")

# 判断笔记是否把引用内容错写成用户本人经历
SELF_EXPERIENCE_RE = re.compile(
    r"(?:^|[，。！？；：\s])你(?:自己|曾|曾经|今年|去年|一年|每天|平时|之前|过去|一直|已经|打算|去)?"
)
QUOTE_MARKER_RE = re.compile(r"(?:引用|摘录|出自|转引|破折号后|原话出自|书摘|作者|别人的|他人|格言|观点出自|方法出自|文章里|来源)")

# v2.1.2：防止随笔笔记给用户原话贴审计/降级标签（上游污染会反向卡住独立评审）
USER_NOTE_DOWNGRADE_RE = re.compile(
    r"(?:"
    r"待验证(?:的)?(?:本人)?(?:判断|结论|假设|观点|说法)"
    r"|降级(?:成|为)待验证"
    r"|(?:只能|只可)当(?:作)?待验证"
    r"|不能当(?:作)?结论(?:引用|用|使用)?"
    r"|不是(?:已经)?(?:核过|验证|核实)(?:过)?的结论"
    r"|只是(?:一条|一个)?(?:个人)?(?:主观)?(?:断言|臆断|猜测)"
    r"|(?:整条|材料里)?(?:没有|缺乏|缺少)(?:给出)?(?:依据|支撑|数据支撑|对比对象|比较口径)"
    r")"
)


def split_dash_attribution(text: str) -> dict:
    """按破折号拆分用户随笔为 own_words（本人原话）与 quoted_text（破折号后引用）。"""
    raw = str(text or "").strip()
    if not raw:
        return {
            "own_words": "",
            "quoted_text": "",
            "speaker_attribution": "self",
            "has_dash_quote": False,
        }
    match = DASH_SPLIT_RE.search(raw)
    if match:
        before = raw[:match.start()].strip()
        after = raw[match.end():].strip()
        if after:
            speaker = "mixed" if before else "quote"
            return {
                "own_words": before,
                "quoted_text": after,
                "speaker_attribution": speaker,
                "has_dash_quote": True,
            }
    if PURE_QUOTE_LEAD_RE.search(raw):
        return {
            "own_words": "",
            "quoted_text": raw,
            "speaker_attribution": "quote",
            "has_dash_quote": False,
        }
    return {
        "own_words": raw,
        "quoted_text": "",
        "speaker_attribution": "self",
        "has_dash_quote": False,
    }


def _extract_key_fragments(text: str) -> list[str]:
    """从引用正文里提取长度 ≥4 的关键中文/数字片段，用于检测归属混淆。"""
    cleaned = re.sub(r'[「」『』“”"\'（）()《》【】\[\]]', " ", str(text or ""))
    parts = re.split(r"[，。！？；：、,\.;:!?\s]+", cleaned)
    fragments = []
    for part in parts:
        part = part.strip()
        if len(part) >= 4:
            fragments.append(part[:10])
    return fragments[:6]


def validate_note_attribution(note: dict, extract: dict | None = None) -> list[str]:
    """校验单条笔记的归属字段（向下兼容老笔记，新笔记与含破折号随笔严格把关）。"""
    problems: list[str] = []
    if not isinstance(note, dict):
        return problems

    speaker = note.get("speaker_attribution")
    own_words = str(note.get("own_words") or "").strip()
    quoted_text = str(note.get("quoted_text") or "").strip()

    if speaker is not None and str(speaker).strip():
        s = str(speaker).strip()
        if s not in VALID_SPEAKERS:
            problems.append(f"speaker_attribution 必须是 {'/'.join(VALID_SPEAKERS)} 之一")
        elif s == "quote" and own_words:
            problems.append("speaker_attribution 为 quote 时 own_words 应为空")
        elif s == "mixed" and not quoted_text:
            problems.append("speaker_attribution 为 mixed 时必须填写 quoted_text（破折号后的引用）")

    is_user_note = False
    raw_text = ""
    if isinstance(extract, dict):
        status = str(extract.get("status") or "")
        raw_text = str(extract.get("text") or "").strip()
        is_user_note = status.startswith("用户原文") and bool(raw_text)
    elif str(speaker or "").strip() == "self" and str(note.get("title") or "").strip() == "随笔":
        is_user_note = True
        raw_text = own_words

    if is_user_note:
        check_fields = [
            str(note.get("gist") or ""),
            *[str(p) for p in (note.get("points") or [])],
            str(note.get("use_for_you") or ""),
        ]
        for text in check_fields:
            m = USER_NOTE_DOWNGRADE_RE.search(text)
            if m and m.group(0) not in raw_text:
                problems.append(
                    f"随笔笔记对用户原话使用了审计/降级口吻（「{m.group(0)}」），请只如实转述原话与上下文"
                )
                break

    if not isinstance(extract, dict) or not is_user_note:
        return problems

    split = split_dash_attribution(raw_text)
    if not split["has_dash_quote"]:
        return problems

    # 含破折号引用的随笔：笔记层必须拆分 quoted_text，不得把引用当成本人原话
    if not quoted_text:
        problems.append("原随笔含破折号后引用，笔记必须填写 quoted_text 标明引用内容")
    if speaker and str(speaker).strip() == "self":
        problems.append("原随笔含破折号后引用，speaker_attribution 不能标为 self（应为 mixed 或 quote）")

    quote_frags = _extract_key_fragments(split["quoted_text"])
    if own_words and any(frag in own_words for frag in quote_frags):
        problems.append("破折号后的引用内容被误写入 own_words（本人原话）")

    # 检查 gist / points 是否把破折号后引用写成用户本人经历而未标注引用
    narrative = [str(note.get("gist") or "")] + [str(p) for p in (note.get("points") or [])]
    for sentence in narrative:
        for frag in quote_frags:
            if frag in sentence and SELF_EXPERIENCE_RE.search(sentence) and not QUOTE_MARKER_RE.search(sentence):
                problems.append("笔记把破折号后的引用内容写成了用户本人经历，请显式标注为引用/摘录")
                return problems

    return problems
