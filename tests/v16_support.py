"""v1.6 测试辅助：用虚构内容生成合格的三层日报、逐篇笔记和独立评审记录。"""

import json
import re
from pathlib import Path

CATEGORIES = ("课题", "点子", "新信息", "真知灼见", "时政热点", "技术突破")

SUMMARY = ("先做小再做大有了可执行的定义：每一版只保留能被验收的部分。你下午砍掉导出报表、只留能验收的主流程，"
           "就是把这条规则当天用上了。这落在你解决难题的主线上：先写成功标准，再决定做多少。")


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
    return json.dumps({"verdict": "PASS", "scores": {"logic": 5, "specific": 5, "attribution": 5, "faithful": 5},
                       "sentences": [{"sid": s["sid"], "ok": True, "issues": [], "why": "成立"} for s in sentences],
                       "problems": [], "comment": comment}, ensure_ascii=False)


def judge_pass(powanjuan, root: Path, day_text: str):
    from datetime import date
    day = date.fromisoformat(day_text)
    dv = powanjuan.daily_v16()
    body = powanjuan._daily_body(root, day)
    return powanjuan.record_judge(root, day, pass_verdict(dv.judge_sentences(body)), "虚构评审模型", "虚构撰写模型")


def make_deliverable(powanjuan, root: Path, daily: Path, day_text: str, summary=SUMMARY):
    """把 run-daily 草稿改成能过 finish-daily 的 v1.6 日报：三层正文＋笔记＋评审通过。"""
    ids = read_ok_ids(powanjuan, root, day_text)
    replace_body(daily, three_layer_body(ids, summary=summary))
    write_notes(powanjuan, root, day_text)
    judge_pass(powanjuan, root, day_text)
    return ids
