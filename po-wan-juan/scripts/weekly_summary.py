#!/usr/bin/env python3
r"""破万卷 v2.2.0 周日周总结：扫描本机已有的三记好（三激好）记录，只输出日期与来源文件名，不输出正文。

三记好记录只留在本机，绝不进公开仓库。默认查找位置：
  <数据目录>\..\三激好留档、..\三记好留档、<数据目录>\三激好留档、<数据目录>\三记好留档、<数据目录>\weekly\三记好
也可用 --source 追加，或在 config.json 里写 "gratitude_dirs": [...]。
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import date, timedelta
from pathlib import Path

TEXT_SUFFIXES = {".txt", ".md", ".markdown", ".json", ".jsonl", ".csv"}
SOURCE_NAMES = ("三激好留档", "三记好留档")

# 行首（允许 #、-、*、【 等前缀）的日期：2026-12-28 / 2026年12月28日 / 12月28日 / 12-28 / 12.28 / 12/28
DATE_HEAD_RE = re.compile(
    r"^[\s#>*\-\[\]【（(]*"
    r"(?:(?P<y>20\d{2})(?:[-/.]|\s*年\s*))?"
    r"(?P<m>\d{1,2})(?:[-/.]|\s*月\s*)(?P<d>\d{1,2})(?![0-9])"
    r"\s*日?"
)
# 日期后面紧跟时间（如 12-28 21:30）的是聊天时间戳，不当作三记好的日期标题
TIME_AFTER_RE = re.compile(r"^\s*\d{1,2}:\d{2}")


def read_text(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "gb18030", "utf-16"):
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, UnicodeError):
            continue
    return raw.decode("utf-8", errors="replace")


def week_days(day: date) -> list[date]:
    monday = day - timedelta(days=day.weekday())
    return [monday + timedelta(days=i) for i in range(7)]


def iso_label(day: date) -> str:
    iso = day.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def gratitude_sources(root: Path | None, extra: list[str] | None = None) -> list[Path]:
    found: list[Path] = []
    if root is not None:
        candidates = [root.parent / name for name in SOURCE_NAMES]
        candidates += [root / name for name in SOURCE_NAMES]
        candidates += [root / "weekly" / "三记好", root / "weekly" / "三激好"]
        config = root / "config.json"
        if config.is_file():
            try:
                for item in json.loads(read_text(config)).get("gratitude_dirs") or []:
                    candidates.append(Path(str(item)).expanduser())
            except (json.JSONDecodeError, OSError, AttributeError):
                pass
        found += candidates
    found += [Path(p).expanduser() for p in (extra or [])]
    unique: list[Path] = []
    for p in found:
        rp = p.resolve() if p.exists() else p
        if rp not in unique:
            unique.append(rp)
    return unique


def _resolve_year(y: str | None, m: int, d: int, days: list[date], fallback_year: int) -> date | None:
    years = [int(y)] if y else sorted({x.year for x in days} | {fallback_year})
    for year in years:
        try:
            candidate = date(year, m, d)
        except ValueError:
            continue
        if candidate in days:
            return candidate
    return None


def scan_gratitude(day: date, root: Path | None, extra: list[str] | None = None) -> dict:
    days = week_days(day)
    hits: dict[str, list[str]] = {d.isoformat(): [] for d in days}
    scanned: list[str] = []
    missing_sources: list[str] = []
    for source in gratitude_sources(root, extra):
        if not source.exists():
            missing_sources.append(str(source))
            continue
        files = [source] if source.is_file() else sorted(
            p for p in source.rglob("*") if p.is_file() and p.suffix.lower() in TEXT_SUFFIXES
        )
        for path in files:
            scanned.append(str(path))
            fallback_year = date.fromtimestamp(path.stat().st_mtime).year
            name_match = DATE_HEAD_RE.match(path.stem)
            if name_match and not TIME_AFTER_RE.match(path.stem[name_match.end():]):
                hit = _resolve_year(name_match.group("y"), int(name_match.group("m")),
                                    int(name_match.group("d")), days, fallback_year)
                if hit and path.name not in hits[hit.isoformat()]:
                    hits[hit.isoformat()].append(path.name)
            try:
                text = read_text(path)
            except OSError:
                continue
            for line in text.splitlines():
                m = DATE_HEAD_RE.match(line)
                if not m or TIME_AFTER_RE.match(line[m.end():]):
                    continue
                hit = _resolve_year(m.group("y"), int(m.group("m")), int(m.group("d")), days, fallback_year)
                if hit and path.name not in hits[hit.isoformat()]:
                    hits[hit.isoformat()].append(path.name)
    collected = [d for d, files in hits.items() if files]
    missing = [d for d, files in hits.items() if not files]
    return {
        "ok": True,
        "date": day.isoformat(),
        "is_sunday": day.weekday() == 6,
        "label": iso_label(day),
        "week_start": days[0].isoformat(),
        "week_end": days[-1].isoformat(),
        "weekly_path": str(root / "weekly" / f"{iso_label(day)}.md") if root else None,
        "collected": collected,
        "missing": missing,
        "sources_by_date": {d: f for d, f in hits.items() if f},
        "scanned_files": scanned,
        "sources_not_found": missing_sources,
        "after_daily": "weekly-summary" if day.weekday() == 6 else "end",
    }


def _md(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.month}月{d.day}日"


def sunday_card_block(scan: dict) -> str:
    saturday = date.fromisoformat(scan["week_end"]) - timedelta(days=1)
    if scan["collected"]:
        have = "、".join(_md(d) for d in scan["collected"])
    else:
        have = "无"
    if scan["missing"]:
        lack = "、".join(_md(d) for d in scan["missing"])
        ask = f"请补充这些日期的三记好：{lack}（每天记 1 件也算；确实没记的说一声即可）。"
    else:
        ask = "本周每天的三记好本机都已有，不用再提供。"
    weekly = scan.get("weekly_path") or f"<数据目录>\\weekly\\{scan['label']}.md"
    return (
        f"\n周日周总结：今天是周日（{scan['label']}）。\n"
        f"1. 聊天记录：请附上 {saturday.month}月{saturday.day}日（周六）22:00 后到今天 22:00 前的微信聊天记录导出 zip。\n"
        f"2. 本周三记好（三激好）：已先查过本机留档，已有 {have}。{ask}\n"
        f"3. 今天的日报 finish-daily 交付后不要结束，继续按 SKILL.md「每周亲读 / 周日周总结」写 {weekly}："
        f"约 1000 字本周认知变化，加「本周三记好」按日期收录（有记录如实收录，尚未收到的如实标注），"
        f"再推荐一篇带原始链接的文章亲自读。三记好原文和周总结只留本机，不上传。\n"
    )


def validate_weekly(path: Path, day: date) -> dict:
    issues: list[str] = []
    if not path.is_file():
        return {"ok": False, "file": str(path), "issues": [f"周总结不存在：{path}"]}
    text = read_text(path)
    days = week_days(day)
    if not re.search(r"^##\s*本周三记好", text, re.MULTILINE):
        issues.append("缺少「## 本周三记好」板块")
    else:
        section = re.split(r"^##\s*本周三记好.*$", text, maxsplit=1, flags=re.MULTILINE)[1]
        section = re.split(r"^##\s+", section, maxsplit=1, flags=re.MULTILINE)[0]
        for d in days:
            forms = (d.isoformat(), f"{d.month}月{d.day}日", f"{d.month:02d}-{d.day:02d}")
            if not any(f in section for f in forms):
                issues.append(f"「本周三记好」没有列出 {d.isoformat()}（有记录如实收录，没有就标注尚未收到）")
    rec = re.search(r"^##\s*本周唯一推荐.*$", text, re.MULTILINE)
    if not rec:
        if not re.search(r"宁缺毋滥", text):
            issues.append("缺少「## 本周唯一推荐」板块")
    else:
        section = text[rec.end():]
        section = re.split(r"^##\s+", section, maxsplit=1, flags=re.MULTILINE)[0]
        if not re.search(r"https?://\S+", section):
            issues.append("推荐文章缺少原始链接")
    return {"ok": not issues, "file": str(path), "label": iso_label(day), "issues": issues}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="周日周总结：扫描本机三记好 / 校验周总结")
    sub = parser.add_subparsers(dest="cmd", required=True)
    scan = sub.add_parser("scan", help="扫描本周已有的三记好，只输出日期")
    scan.add_argument("--date", required=True)
    scan.add_argument("--root")
    scan.add_argument("--source", action="append")
    scan.add_argument("--card", action="store_true", help="输出周日执行卡补充段")
    val = sub.add_parser("validate", help="校验周总结含本周三记好与带链接的推荐")
    val.add_argument("--date", required=True)
    val.add_argument("--file", required=True)
    args = parser.parse_args(argv)
    day = date.fromisoformat(args.date)
    if args.cmd == "scan":
        root = Path(args.root).expanduser().resolve() if args.root else None
        result = scan_gratitude(day, root, args.source)
        if args.card:
            print(sunday_card_block(result) if result["is_sunday"] else "", end="")
        else:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    result = validate_weekly(Path(args.file).expanduser(), day)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
