"""v1.6 测试辅助：用虚构内容生成合格的三层日报、逐篇笔记和独立评审记录。"""

import json
import re
from pathlib import Path

CATEGORIES = ("课题", "点子", "新信息", "真知灼见", "时政热点", "技术突破")

SUMMARY = ("先做小再做大有了可执行的定义：每一版只保留能被验收的部分。你下午砍掉导出报表、只留能验收的主流程，"
           "就是把这条规则当天用上了。这落在你解决难题的主线上：先写成功标准，再决定做多少。"
           "你中午写下的那句话和今天读到的评测方法是同一个判断：没有验收标准的演示再好看也留不住人，"
           "所以范围要按能不能验收来划，不按功能多少来划。明天开工前你要做的不是再补一个功能，"
           "而是把主流程的验收标准写成一句能核对的话；写不出来，说明这块还没想清楚，先别加进来。"
           "把它当成一条能反复用的规则，而不是今天的一时兴起：下次有人提新功能，先问这块怎么验收，"
           "答不上来就先不进这一版。你读到的评测方法也印证了这一点：评测集要拿真实失败用例攒，"
           "改一次提示词就跑一遍回归，不然修好一处、坏掉三处没人发现。"
           "这两件事叠在一起，说明你现在缺的不是想法，而是把想法变成一句能核对的话。")


def three_layer_body(ids, summary=SUMMARY, gains=8, not_kept=()):
    ids = list(ids) or ["001"]
    lines = [summary, "", "## 今日收获", ""]
    for n in range(gains):
        sid = ids[n % len(ids)]
        lines.append(f"{n + 1}. 虚构知识点{n + 1}：验收标准要写在需求第一行。对你有什么用：定范围时先问能不能验收。〔{sid}〕")
    lines += ["", "## 分类档案", ""]
    keep = [i for i in ids if i not in not_kept]
    for index, category in enumerate(CATEGORIES):
        lines += [f"### {category}", ""]
        mine = keep[index::len(CATEGORIES)]
        lines += [f"- 〔{sid}〕虚构档案条目：讲验收先行。" for sid in mine] or ["无"]
        lines.append("")
    lines += ["### 读过但不留", ""]
    lines += [f"- 〔{sid}〕虚构的当时情绪记录，没有可保留的信息，不单独归档。" for sid in not_kept] or ["无"]
    return "\n".join(lines)


def replace_body(daily: Path, body: str) -> None:
    import importlib.util
    script = Path(__file__).resolve().parents[1] / "po-wan-juan" / "scripts" / "powanjuan.py"
    spec = importlib.util.spec_from_file_location("pwj_support", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    text = daily.read_text(encoding="utf-8")
    old, _ = mod.split_daily_body(text)
    daily.write_text(text.replace(old, "\n" + body + "\n", 1), encoding="utf-8")


def write_notes(powanjuan, root: Path, day_text: str, skip=()):
    from datetime import date
    day = date.fromisoformat(day_text)
    folder = root / "memory" / "notes" / day_text
    folder.mkdir(parents=True, exist_ok=True)
    written = []
    for entry in powanjuan.load_day_extracts(root, day):
        status = str(entry.get("status") or "")
        if not status.startswith(powanjuan.READ_OK_PREFIXES) or powanjuan.pending_image_files(entry):
            continue
        sid = re.sub(r"^\d{8}-", "", entry["id"])
        if sid in skip:
            continue
        note = {"id": entry["id"], "read": True, "title": "虚构", "gist": "虚构笔记：讲验收先行。",
                "points": ["验收标准写在第一行"], "category": "点子", "keep": True,
                "use_for_you": "定范围", "not_keep_reason": ""}
        (folder / f"{entry['id']}.json").write_text(json.dumps(note, ensure_ascii=False), encoding="utf-8")
        written.append(sid)
    return written


def read_ok_ids(powanjuan, root: Path, day_text: str):
    from datetime import date
    out = []
    for entry in powanjuan.load_day_extracts(root, date.fromisoformat(day_text)):
        if str(entry.get("status") or "").startswith(powanjuan.READ_OK_PREFIXES) and not powanjuan.pending_image_files(entry):
            out.append(re.sub(r"^\d{8}-", "", entry["id"]))
    return out


def pass_verdict(sentences, comment="虚构评审：全部通过。"):
    quote = sentences[0]["text"] if sentences else "虚构判断句，必须来自日报。"
    para_nums = sorted({
        s.get("paragraph", 1) for s in sentences
        if isinstance(s, dict) and s.get("layer") == "今日摘要"
    }) or [1]
    para_rows = [{"paragraph": p, "belongs_to": "主线", "why": f"第 {p} 段围绕验收先行主线展开。"} for p in para_nums]
    return json.dumps({"verdict": "PASS",
                       "has_insight": True, "insight_quote": quote,
                       "insight_irreplaceable": True,
                       "insight_delta": "把他的原话与当天评测方法合成可核对的范围规则，比原话多说清了取舍标准。",
                       "reusable": True, "reusable_quote": quote,
                       "tone_boundary": True, "tone_check": "同行朋友视角，无纠错、挑刺或派任务。",
                       "mainline_focus": True, "mainline": "用可验收标准划定每版范围。",
                       "paragraph_mainlines": para_rows,
                       "scores": {"logic": 5, "specific": 5, "attribution": 5, "faithful": 5, "value": 5},
                       "sentences": [{"sid": s["sid"], "ok": True, "issues": [], "why": "成立"} for s in sentences],
                       "problems": [], "comment": comment}, ensure_ascii=False)


def judge_pass(powanjuan, root: Path, day_text: str):
    from datetime import date
    day = date.fromisoformat(day_text)
    dv = powanjuan.daily_v16()
    body = powanjuan._daily_body(root, day)
    return powanjuan.record_judge(root, day, pass_verdict(dv.judge_sentences(body)), "Kimi K3.1 Pro 高速", "MiniMax M4 高速")


def make_deliverable(powanjuan, root: Path, daily: Path, day_text: str, summary=SUMMARY):
    """把 run-daily 草稿改成能过 finish-daily 的 v1.6 日报：三层正文＋笔记＋评审通过。"""
    ids = read_ok_ids(powanjuan, root, day_text)
    replace_body(daily, three_layer_body(ids, summary=summary))
    write_notes(powanjuan, root, day_text)
    judge_pass(powanjuan, root, day_text)
    return ids
