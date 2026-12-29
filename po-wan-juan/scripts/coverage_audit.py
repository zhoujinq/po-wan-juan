#!/usr/bin/env python3
"""破万卷按天覆盖审计（只读）。

检查按天是否接上（v2.0.2）：
1) 微信聊天记录是否已入档（archive_dir/聊天记录/*.txt）
2) 已入档的消息是否已进入某天的 items-<date>.jsonl（抽取）
3) 有抽取的日期是否有同日日报（daily/<date>.md；严格一日一档，不合并多天）
4) 无聊天记录的自然日是否已有空日占位日报

同时扫描 WeChatBridge 的 Ready 收件箱，提示尚未入档的 zip。
默认只读；加 --fill-empty-days 时可为「无聊天记录」缺日报的自然日写入空日占位。
退出码 0 = 没有发现缺口；1 = 有缺口。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

DATE_CN_RE = re.compile(r"(\d{4})年(\d{1,2})月(\d{1,2})日")
DATE_ISO_RE = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})")
HEADER_TS_RE = re.compile(
    r"^\d{4}年\d{1,2}月\d{1,2}日\s+\d{1,2}:\d{2}(?::\d{2})?\s*$"
    r"|^\d{4}-\d{1,2}-\d{1,2}\s+\d{1,2}:\d{2}(?::\d{2})?\s*$"
)
DAILY_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})(?:-重写版)?\.md$")
ZIP_DATE_RE = re.compile(r"(\d{4})(\d{2})(\d{2})")


def norm_date(value) -> date | None:
    text = str(value or "")
    match = DATE_CN_RE.search(text) or DATE_ISO_RE.search(text)
    if not match:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None


def archive_dir_from_config(root: Path) -> Path:
    config = root / "config.json"
    if config.is_file():
        try:
            data = json.loads(config.read_text(encoding="utf-8-sig"))
            if isinstance(data, dict):
                value = data.get("archive_dir")
                if value:
                    return Path(value)
        except (ValueError, OSError):
            pass
    return root.parent / "每日聊天记录落盘存档"


def scan_archive(archive_dir: Path) -> dict[date, int]:
    counts: dict[date, int] = defaultdict(int)
    folder = archive_dir / "聊天记录"
    if not folder.is_dir():
        return counts
    for path in sorted(folder.glob("*.txt")):
        lines = path.read_text(encoding="utf-8-sig", errors="ignore").splitlines()
        prev = ""
        for line in lines:
            text = line.strip()
            if HEADER_TS_RE.match(text) and (prev.startswith("·") or prev.startswith("•")):
                day = norm_date(text)
                if day:
                    counts[day] += 1
            if text:
                prev = text
    return counts


def scan_items(state_dir: Path) -> tuple[dict[date, set[date]], dict[date, int]]:
    covered: dict[date, set[date]] = defaultdict(set)
    counts: dict[date, int] = defaultdict(int)
    for path in sorted(state_dir.glob("items-*.jsonl")):
        file_day = norm_date(path.stem.replace("items-", ""))
        if not file_day:
            continue
        for line in path.read_text(encoding="utf-8-sig", errors="ignore").splitlines():
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if not isinstance(item, dict):
                continue
            day = norm_date(item.get("message_time") or item.get("time"))
            if day:
                covered[day].add(file_day)
                counts[day] += 1
    return covered, counts


def scan_daily(daily_dir: Path) -> dict[date, list[str]]:
    out: dict[date, list[str]] = defaultdict(list)
    if not daily_dir.is_dir():
        return out
    for path in sorted(daily_dir.glob("*.md")):
        match = DAILY_RE.match(path.name)
        if match:
            try:
                day_obj = date.fromisoformat(match.group(1))
            except ValueError:
                continue
            out[day_obj].append(path.name)
    return out


def has_day_backup(root: Path, day: date) -> bool:
    """按天备份：inbox/<date>/ 里有文件，或 inbox/<date>.md 存在且非空。"""
    folder = root / "inbox" / day.isoformat()
    if folder.is_dir() and any(path.is_file() for path in folder.rglob("*")):
        return True
    single = root / "inbox" / f"{day.isoformat()}.md"
    return single.is_file() and single.stat().st_size > 100


def archived_zip_hashes(archive_dir: Path) -> tuple[set[str], set[str], set[str]]:
    hashes: set[str] = set()
    names: set[str] = set()
    anchor_days: set[str] = set()
    record = archive_dir / "_入档记录.jsonl"
    if record.is_file():
        for line in record.read_text(encoding="utf-8-sig", errors="ignore").splitlines():
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if not isinstance(item, dict):
                continue
            if item.get("zip_sha256"):
                hashes.add(str(item["zip_sha256"]).lower())
            if item.get("zip_name"):
                names.add(str(item["zip_name"]))
            if item.get("anchor_date"):
                anchor_days.add(str(item["anchor_date"]))
    raw = archive_dir / "原始zip"
    if raw.is_dir():
        for path in raw.glob("*.zip"):
            names.add(path.name)
    return hashes, names, anchor_days


def scan_unarchived_ready_zips(archive_dir: Path, since: date) -> list[dict]:
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        return []
    ready = Path(local) / "WeChatBridge" / "Inbox" / "Ready"
    if not ready.is_dir():
        return []
    hashes, names, anchor_days = archived_zip_hashes(archive_dir)
    unarchived: list[dict] = []
    for path in sorted(ready.glob("*/files/*.zip")):
        stamp = ZIP_DATE_RE.search(path.name)
        day = None
        if stamp:
            try:
                day = date(int(stamp.group(1)), int(stamp.group(2)), int(stamp.group(3)))
            except ValueError:
                day = None
        if day and day < since:
            continue
        if day and day.isoformat() in anchor_days:
            # 当天晚些时候已有入档批次（通常覆盖更全），更早的快照视为已覆盖。
            continue
        if path.name in names:
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest in hashes:
            continue
        unarchived.append({
            "name": path.name,
            "day": day.isoformat() if day else "",
            "bytes": path.stat().st_size,
            "path": str(path),
        })
    return unarchived


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="破万卷按天覆盖审计（只读）")
    parser.add_argument("--root", required=True, help="数据目录（含 daily/、state/、config.json）")
    parser.add_argument("--from", dest="start", help="起始日期 YYYY-MM-DD（默认取最早有记录的一天）")
    parser.add_argument("--to", dest="end", help="结束日期 YYYY-MM-DD（默认今天）")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    parser.add_argument("--fill-empty-days", action="store_true",
                        help="v2.0.2：对无聊天记录且缺日报的自然日写入空日占位（会写 daily/）")
    args = parser.parse_args(argv)

    root = Path(args.root).expanduser().resolve()
    archive_dir = archive_dir_from_config(root)
    archive_counts = scan_archive(archive_dir)
    item_days, item_counts = scan_items(root / "state")
    daily_days = scan_daily(root / "daily")

    all_days = set(archive_counts) | set(item_days) | set(daily_days)
    try:
        start = date.fromisoformat(args.start) if args.start else (min(all_days) if all_days else date.today())
        end = date.fromisoformat(args.end) if args.end else date.today()
    except ValueError as exc:
        print(f"日期格式无效：{exc}（应为 YYYY-MM-DD）", file=sys.stderr)
        return 2
    if end < start:
        print("结束日期早于起始日期", file=sys.stderr)
        return 2

    unarchived = scan_unarchived_ready_zips(archive_dir, start)
    # 当天聊天已经入档（通常由更晚的完整批次覆盖）时，白天的快照不算缺口。
    unarchived = [
        item for item in unarchived
        if not (item.get("day") and archive_counts.get(date.fromisoformat(item["day"]), 0) > 0)
    ]
    unarchived_days = {d["day"] for d in unarchived if d.get("day")}
    rows: list[dict] = []
    missing: list[dict] = []
    pwj_mod = None
    cursor = start
    while cursor <= end:
        key = cursor.isoformat()
        chat_n = archive_counts.get(cursor, 0)
        source_days = sorted(item_days.get(cursor, set()))
        source_files = [f"items-{d.isoformat()}.jsonl" for d in source_days]
        has_items = bool(source_days)
        same_day_daily = daily_days.get(cursor, [])
        later_daily = sorted({d for d in source_days if d in daily_days})
        status = []
        if chat_n == 0 and not has_items and not same_day_daily:
            status.append("无聊天记录")
            if getattr(args, "fill_empty_days", False):
                try:
                    if pwj_mod is None:
                        import importlib.util
                        pwj_path = Path(__file__).resolve().parent / "powanjuan.py"
                        spec = importlib.util.spec_from_file_location("pwj_empty", pwj_path)
                        assert spec is not None and spec.loader is not None
                        pwj_mod = importlib.util.module_from_spec(spec)
                        spec.loader.exec_module(pwj_mod)
                    pwj_mod.write_empty_day_daily(root, cursor)
                    status.append("空日占位")
                except Exception as exc:  # noqa: BLE001
                    status.append("缺空日占位")
                    missing.append({"date": key, "reason": f"写入空日占位失败：{exc}", "chat_messages": 0})
            else:
                status.append("缺空日占位")
                missing.append({"date": key, "reason": "无聊天记录且缺少空日占位日报", "chat_messages": 0})
        if chat_n > 0 and not has_day_backup(root, cursor):
            status.append("缺按天备份")
            missing.append({"date": key, "reason": "有聊天归档，但 inbox 没有当天备份", "chat_messages": chat_n})
        if chat_n > 0 and not has_items:
            status.append("缺抽取")
            missing.append({"date": key, "reason": "有聊天归档但没有进入任何 items 抽取", "chat_messages": chat_n})
        elif has_items and not same_day_daily and not later_daily:
            status.append("缺日报")
            missing.append({"date": key, "reason": "有抽取但没有对应日报", "source_files": source_files})
        elif has_items and not same_day_daily and later_daily:
            status.append("违规合并到 " + "、".join(d.isoformat() for d in later_daily) + "（须一日一档）")
            missing.append({
                "date": key,
                "reason": "有抽取但无同日日报（内容被并入其他日，v2.0.2 禁止）",
                "source_files": source_files,
            })
        if not status:
            status.append("完整")
        if key in unarchived_days:
            status.append("有未入档 zip")
        rows.append({
            "date": key,
            "chat_messages": chat_n,
            "items": item_counts.get(cursor, 0),
            "item_files": source_files,
            "daily": same_day_daily,
            "status": "；".join(status),
        })
        cursor += timedelta(days=1)

    ok = not missing and not unarchived
    payload = {
        "ok": ok,
        "root": str(root),
        "archive_dir": str(archive_dir),
        "from": start.isoformat(),
        "to": end.isoformat(),
        "missing": missing,
        "unarchived_zips": unarchived,
        "rows": rows,
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"数据目录：{root}")
        print(f"聊天存档：{archive_dir}")
        print(f"范围：{start.isoformat()} ~ {end.isoformat()}")
        print("")
        print(f"{'日期':<12}{'聊天':>6}{'items':>7}  状态")
        for row in rows:
            print(f"{row['date']:<12}{row['chat_messages']:>6}{row['items']:>7}  {row['status']}")
        if missing:
            print("")
            print("缺口：")
            for item in missing:
                print(f"- {item['date']}：{item['reason']}")
        if unarchived:
            print("")
            print("WeChatBridge 里尚未入档的 zip：")
            for item in unarchived:
                print(f"- {item['day'] or '?'} {item['name']}（{item['bytes']} B）")
        print("")
        print("结果：" + ("完整，无缺口。" if ok else "有缺口，需要补齐或明确标注。"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())