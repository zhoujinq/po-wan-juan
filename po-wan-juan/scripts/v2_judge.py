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

GAINS_RUBRIC_ADDENDUM = (
    "## 「今日收获」格式与行动句口径（v2.0.0）\n"
    "- 「今日收获」每条固定格式为「具体知识/判断 + 对你有什么用 + 〔编号〕」，不要把正常的「对你有什么用」误判成空泛建议。\n"
    "- **行动句边界（95% 生活/个人成长原则）**：严禁凭空替读者派任务；默认不写工作、客户或跟单动作。"
    "唯一例外是读者在私人微信原话里明确主动提到了某个客户/工作难题（例如「这个客户很难搞，下一步怎么攻克」），才允许顺着原话落具体工作动作。"
)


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
    """计算分层轮次预算：事实/归属类不设上限，纯措辞类最多 3 轮。"""
    current_cls = classify_judge_issues(current_record)
    style_rounds = 0
    for item in history:
        if item.get("pass"):
            continue
        cat = item.get("issue_category")
        if cat == "style_only":
            style_rounds += 1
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
