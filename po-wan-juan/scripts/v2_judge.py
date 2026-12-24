#!/usr/bin/env python3
"""破万卷 v2.0.0：独立评审增强（分号不误切句、防跨轮翻案、分层轮次判定、今日收获口径）。

只用标准库。
"""

from __future__ import annotations

import re

# v2.0.0：修复分号误切句——中文分号「；」与英文「;」是句内并列/转折，不再切为独立句子
SENTENCE_SPLIT_RE = re.compile(r"(?<=[。！？!?])")

HARD_FACT_TAGS = frozenset({"unfaithful", "misattribution"})
STYLE_TAGS = frozenset({"logic", "generic", "speculation", "banned", "restatement", "low_value"})
STYLE_ROUND_LIMIT = 3

# v2.1.0-r2：逐段主线归属枚举与同义规避词
ALLOWED_PARAGRAPH_BELONGS = frozenset({"主线", "副线", "无关"})
OFF_TOPIC_SYNONYMS = ("无关", "不相关", "无关联", "弱相关", "硬串", "拼盘", "偏离", "凑数")

# v2.1.0-r3：评审与写作解耦——拦截可照抄替写句；排除描述作者已改结果的复审确认语
JUDGE_REWRITE_RE = re.compile(
    r"(?P<verb>"
    r"(?:改为|改成|改写为|改写成|替换成|替换为|换成|重写为|重写成|"
    r"可改为|可改成|可写成|可以写成|建议改为|建议改成|建议改写为|建议写成|建议写作|建议表述为|"
    r"不妨改成|不妨改为|直接写成|可以直接用|可直接用|示范|参考改写|参考写法|改句|写成)"
    r"\s*(?:[^「『\"“：:\n]{0,8})?\s*[：:「『\"“]"
    r")"
    r"|"
    r"(?P<eg>例如|比如|譬如)\s*[「『\"“]"
)

# v2.1.0-r4：确认语判定只看当前分句（逗号也算分句边界），且必须有完成态、同一分句内没有建议/情态词
_CLAUSE_BOUNDARY_RE = re.compile(r"[。！？!?;；\n，,]")
_DONE_MARKER_RE = re.compile(r"确已|已")  # 「已」同时覆盖 已经/本轮已/这轮已/这版已/已将/已把
_SUGGEST_CUE_RE = re.compile(
    r"建议|可以|应该|应当|应(?!用)|不妨|需要|必须|须|最好|请|试试|试着|改一下|不如|换成|可"
)
# 无「已」的转述式过去：主语 + 把/将 + …改成「…」，且同一句后文有回顾性确认
_NARRATIVE_BA_RE = re.compile(r"(?:作者|原文|他|她|读者|正文|日报|本轮|这轮|这版|上一轮|第二轮|第[一二三四五六七八九十\d]+轮)")
_RETRO_CUE_RE = re.compile(
    r"这是他的决定|这是她的决定|他的决定|她的决定|转述即可|处理得当|归属|正确|无误|一致|"
    r"得当|恰当|合理|准确|符合|已"
)
_ROUND_LABEL_RE = re.compile(r"上一轮|上轮|第二轮|第三轮|第[一二三四五六七八九十\d]+轮|本轮|这轮|这版")
# 「例如/比如」引用已有原话的线索
_QUOTE_REF_BEFORE_RE = re.compile(r"原话|原文|引用|引了|写道|写到|写下|写的|提到|提及|说过|说到|说的|记录|记下|摘")
# 「第2句」「S14」只有紧挨在「例如/比如」前面时才算指代稿中已有句子（句首编号标签如「S25：…，例如」不算）
_QUOTE_REF_LOC_RE = re.compile(r"(?:第\s*\d+\s*句|S\d+)\s*(?:里|中|的|原文)?\s*$")
_QUOTE_REF_AFTER_RE = re.compile(r"原话|原文|引用|他的话|她的话|他自己|写下|提到")
_REPLACE_LEAD_RE = re.compile(r"写|改|换|落点|表述|表达|措辞|润色|调整|方向")


def _clause_before(text: str, pos: int) -> str:
    left = text[:pos]
    bounds = list(_CLAUSE_BOUNDARY_RE.finditer(left))
    return left[bounds[-1].end():] if bounds else left


def _prev_clause(text: str, pos: int) -> str:
    left = text[:pos]
    bounds = list(_CLAUSE_BOUNDARY_RE.finditer(left))
    if not bounds:
        return ""
    end = bounds[-1].start()
    prev = left[:end]
    pb = list(_CLAUSE_BOUNDARY_RE.finditer(prev))
    return prev[pb[-1].end():] if pb else prev


def _rest_of_sentence(text: str, pos: int) -> str:
    m = re.search(r"[。！？!?\n]", text[pos:])
    return text[pos: pos + m.start()] if m else text[pos:]


def _after_quote(text: str, pos: int) -> str:
    """匹配点（含开引号）之后到对应闭引号之后的一小段。"""
    tail = text[pos:]
    m = re.search(r"[」』\"”]", tail[1:])
    return tail[m.end() + 1: m.end() + 1 + 16] if m else tail


def _is_past_tense_confirmation(text: str, match_start: int, match_end: int | None = None) -> bool:
    """当前分句在叙述已完成的修改（或无建议语气地转述他/作者已做的改动）时，不算替写泄漏。"""
    clause = _clause_before(text, match_start)
    if _SUGGEST_CUE_RE.search(clause):
        return False
    if _DONE_MARKER_RE.search(clause):
        return True
    if _NARRATIVE_BA_RE.search(clause) and re.search(r"[把将]", clause):
        rest = _rest_of_sentence(text, match_end if match_end is not None else match_start)
        if _ROUND_LABEL_RE.search(clause) or _RETRO_CUE_RE.search(rest):
            return True
    return False


def _is_existing_quote_reference(text: str, match: re.Match) -> bool:
    """「例如/比如『…』」是在引用他的原话或稿中已有句子，而不是给替换句。"""
    clause = _clause_before(text, match.start())
    if _REPLACE_LEAD_RE.search(clause):
        return False
    if _QUOTE_REF_BEFORE_RE.search(clause) or _QUOTE_REF_LOC_RE.search(clause):
        return True
    prev = _prev_clause(text, match.start())
    if prev and not _REPLACE_LEAD_RE.search(prev) and _QUOTE_REF_BEFORE_RE.search(prev):
        return True
    after = _after_quote(text, match.end())
    return bool(_QUOTE_REF_AFTER_RE.search(after))


def _text_has_rewrite_leak(text: str) -> bool:
    for match in JUDGE_REWRITE_RE.finditer(text):
        if match.group("eg"):
            if not _is_existing_quote_reference(text, match):
                return True
            continue
        if not _is_past_tense_confirmation(text, match.start(), match.end()):
            return True
    return False


def find_judge_rewrite_leak(verdict: dict) -> list[str]:
    """检测评审输出是否夹带可直接照抄的改写句（返回命中的字段位置列表）。"""
    hits: list[str] = []
    for idx, problem in enumerate(verdict.get("problems") or [], 1):
        if isinstance(problem, str) and _text_has_rewrite_leak(problem):
            hits.append(f"problems[{idx}]")
    comment = verdict.get("comment")
    if isinstance(comment, str) and _text_has_rewrite_leak(comment):
        hits.append("comment")
    for row in verdict.get("sentences") or []:
        if isinstance(row, dict):
            why = row.get("why")
            if isinstance(why, str) and _text_has_rewrite_leak(why):
                hits.append(f"sentences[{row.get('sid') or '?'}].why")
    return hits

GAINS_RUBRIC_ADDENDUM = (
    "## 「今日收获」格式与行动句口径（v2.0.0）\n"
    "- 「今日收获」每条固定格式为「具体知识/判断 + 对你有什么用 + 〔编号〕」，不要把正常的「对你有什么用」误判成空泛建议。\n"
    "- **行动句边界（95% 生活/个人成长原则）**：严禁凭空替读者派任务；默认不写工作、客户或跟单动作。"
    "唯一例外是读者在私人微信原话里明确主动提到了某个客户/工作难题（例如「这个客户很难搞，下一步怎么攻克」），才允许顺着原话落具体工作动作。"
)


# v2.1.0：反橡皮图章独立评审硬门（语气边界、单主线聚焦、洞见不可替代性、评审与写作解耦）
V210_JUDGE_ADDENDUM = """## v2.1.0 反橡皮图章硬门（优先于上文所有口径）

定位：读者要的是「懂他的同行朋友」，不是老师、教练或上司。

1. **语气边界 tone_boundary**（第一红线）：只有出现以下情况（包括换说法的变体），才判 tone_boundary=false，并在 tone_check 里指出句子编号：
   - 评判、降级他的原话（如「先降级成待验证假设」「只是断言」）；
   - 挑他原话或记录的刺、审讯式追问（如「你只留下一句……没说是……」「却没记价格、数量和理由」）；
   - 凭空替读者布置新任务、下命令/祈使句（如「行动：……」「小动作：……」「你的下一步：……」「下一步：先把……」「你可以试试：……」「建议你今晚……」「你今晚去……」「你自己补……」「你该练的是……」）。
   **以下不算派任务（不得误判 tone_boundary=false）**：
   - 「今日收获」中正常说明「对你有什么用」的落点，只要不含「行动：」「小动作：」「你的下一步：」这类派任务标签且不是命令/祈使句，不算派任务；
   - 顺着读者原话转述读者自己已经定好的安排或决定（如他自己定的作息、闹钟或计划），不算派任务；
   - 摘要或收获中基于当天材料给出的正常判断句，不算派任务。
2. **单主线聚焦 mainline_focus**：今日摘要出现多条互不相干的线并排拼盘、把不相干材料硬说成「指向同一处」「同一个判断」、副线只并列摘抄两句原话却没有判断、或摘要外露 009/018/第 009 条/（009）这类内部编号，mainline_focus 必须为 false。只写 1 条主线、最多带 1 条与他原话直接相连且有判断的副线，才算 true。
3. **洞见不可替代性 insight_irreplaceable + insight_delta**（反安慰性常识硬门）：
   - 仅当 insight_quote **只对他、只对今天成立**（换一天或换一个人就会失效或变空）时，insight_irreplaceable 才为 true；若只是「先保状态才能进步」「熬过低谷就会变强」这类安慰性常识或泛泛鸡汤，insight_irreplaceable 必须为 false，且对应句子标 platitude。
   - insight_delta 必须用一句具体的话（不少于 8 个有效字，不能填「无」「没有」「同上」或照抄 insight_quote）写清：insight_quote **比他自己的原话多说清楚了什么**（若只是把他的原话换词复述，insight_irreplaceable 必须为 false）。
4. **评审与写作解耦（严禁替写）**：problems / comment / why 里只写「哪一句、违背哪条标准、朝什么方向改」，**严禁给出可直接照抄的改写句子（不要写「改成『……』」「改为：……」「建议写成『……』」）**；代码会拦截替写句并判本次评审无效、要求重跑。

输出 JSON 里必须额外包含：
- "tone_boundary": true 或 false
- "mainline_focus": true 或 false
- "insight_irreplaceable": true 或 false
- "insight_delta": "一句话写清 insight_quote 比他自己原话多说清楚了什么（实质说明，不可敷衍或照抄）"
- "mainline": "今日摘要的主线，一句话（必填）"
- "paragraph_mainlines": [{"paragraph": 1, "belongs_to": "主线 或 副线 或 无关", "why": "一句话"}]（条数必须严格等于今日摘要实际自然段数，belongs_to 只能填「主线」「副线」「无关」三选一）
- "tone_check": "一句话核查是否存在纠错、挑刺、降级或派任务（若有，写句子编号）"
"""


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", str(text or "")).strip()


def build_anti_flip_section(prev_record: dict | None, current_sentences: list[dict]) -> str:
    """生成防跨轮翻案提示词段：回传上一轮通过且正文未改的句子，禁止无故翻案。"""
    if not isinstance(prev_record, dict):
        return ""
    prev_verdict = prev_record.get("verdict")
    prev_sents = prev_record.get("sentences")
    if not isinstance(prev_verdict, dict) or not isinstance(prev_sents, list):
        return ""

    prev_text_by_sid = {
        str(s.get("sid")): _norm(s.get("text"))
        for s in prev_sents
        if isinstance(s, dict) and s.get("sid")
    }
    passed_norms: set[str] = set()
    prev_problems: list[str] = []
    for row in prev_verdict.get("sentences") or []:
        if not isinstance(row, dict):
            continue
        sid = str(row.get("sid") or "")
        tags = [t for t in (row.get("issues") or []) if isinstance(t, str) and t.strip()]
        if row.get("ok") is True and not tags:
            norm = prev_text_by_sid.get(sid)
            if norm:
                passed_norms.add(norm)
        elif row.get("ok") is False or tags:
            why = str(row.get("why") or "").strip()
            prev_problems.append(f"- 上一轮 {sid}（{'/'.join(tags) or 'FAIL'}）：{why}")

    unchanged_passed = [
        s["sid"]
        for s in current_sentences
        if _norm(s.get("text")) in passed_norms
    ]
    if not unchanged_passed and not prev_problems:
        return ""

    lines = ["## 上一轮评审结论（防跨轮翻案硬约束）"]
    if unchanged_passed:
        lines.append(
            "- **上一轮 PASS 且正文未改动的句子**：" + "、".join(unchanged_passed) + "。"
        )
        lines.append(
            "- **禁止翻案规则**：上述句子上一轮已通过且正文一字未改，禁止因纯措辞偏好变动推翻为 FAIL；"
            "仅当发现此前遗漏的硬性事实错误或引用归属错误（unfaithful / misattribution）时才允许标错。"
        )
    if prev_problems:
        lines.append("- **上一轮待修问题（本轮重点核查是否已修好）**：")
        lines.extend(prev_problems[:10])
    return "\n".join(lines)


def classify_judge_issues(record: dict) -> dict:
    """把本轮评审问题分为硬性事实/归属类（必须修完、不设上限）与纯措辞/表达类（限 3 轮）。"""
    if not isinstance(record, dict) or record.get("pass"):
        return {
            "category": "none",
            "has_fact_or_attribution": False,
            "has_style_only": False,
            "fact_tags": [],
            "style_tags": [],
        }

    fact_tags: set[str] = set()
    style_tags: set[str] = set()
    verdict = record.get("verdict") if isinstance(record.get("verdict"), dict) else {}
    for row in verdict.get("sentences") or []:
        if not isinstance(row, dict):
            continue
        for tag in row.get("issues") or []:
            if tag in HARD_FACT_TAGS:
                fact_tags.add(tag)
            elif tag in STYLE_TAGS:
                style_tags.add(tag)

    gates = record.get("gates") if isinstance(record.get("gates"), dict) else {}
    if any(v is False for v in gates.values()):
        style_tags.add("evidence_gate")

    for issue in record.get("issues") or []:
        text = str(issue)
        if any(k in text for k in ("归因", "引用", "来源不符", "编造", "misattribution", "unfaithful")):
            fact_tags.add("fact_or_attribution")

    has_fact = bool(fact_tags)
    has_style_only = (not has_fact) and (bool(style_tags) or bool(record.get("issues")))
    category = "fact_or_attribution" if has_fact else ("style_only" if has_style_only else "none")
    return {
        "category": category,
        "has_fact_or_attribution": has_fact,
        "has_style_only": has_style_only,
        "fact_tags": sorted(fact_tags),
        "style_tags": sorted(style_tags),
    }


def round_budget_status(history: list[dict], current_record: dict, style_limit: int = STYLE_ROUND_LIMIT) -> dict:
    """计算分层轮次预算：事实/归属类不设上限，纯措辞类最多 3 轮；无效评审不占写作修改轮数。"""
    current_cls = classify_judge_issues(current_record)
    style_rounds = 0
    for item in history:
        if item.get("pass") or item.get("judge_invalid"):
            continue
        cat = item.get("issue_category")
        if cat == "style_only":
            style_rounds += 1

    # 无效评审：不计入措辞轮数，直接提示重跑评审
    if current_record.get("judge_invalid"):
        return {
            "category": "judge_invalid",
            "unlimited": True,
            "style_rounds_used": style_rounds,
            "style_round_limit": style_limit,
            "can_continue": True,
            "advice": "本次评审无效（夹带可照抄改写句）：无需改日报正文，请直接重跑独立评审 judge-run。",
        }

    if not current_record.get("pass") and current_cls["category"] == "style_only":
        # 如果当前记录尚未计入 history，则 +1；若已在末尾，不重复计数
        if not history or history[-1].get("time") != current_record.get("time"):
            style_rounds += 1

    if current_record.get("pass"):
        return {
            "category": "none",
            "unlimited": False,
            "style_rounds_used": style_rounds,
            "style_round_limit": style_limit,
            "can_continue": False,
            "advice": "独立评审已通过。",
        }

    if current_cls["has_fact_or_attribution"]:
        return {
            "category": "fact_or_attribution",
            "unlimited": True,
            "style_rounds_used": style_rounds,
            "style_round_limit": style_limit,
            "can_continue": True,
            "advice": "存在事实或引用归属硬错：必须彻底修完，不受轮次上限限制。",
        }

    can_continue = style_rounds < style_limit
    advice = (
        f"纯措辞/表达类问题（已用 {style_rounds}/{style_limit} 轮）：按问题清单改写后重跑。"
        if can_continue
        else f"纯措辞/表达类问题已达上限（{style_rounds}/{style_limit} 轮）：停止无休止拉扯，请把分歧交用户拍板。"
    )
    return {
        "category": "style_only",
        "unlimited": False,
        "style_rounds_used": style_rounds,
        "style_round_limit": style_limit,
        "can_continue": can_continue,
        "advice": advice,
    }
