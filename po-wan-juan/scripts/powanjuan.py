#!/usr/bin/env python3
"""破万卷：无第三方依赖的本地初始化、归档、去重、选择加入、周计算与输出校验工具。"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None

SCHEMA_VERSION = 1
DAILY_LIMIT = 400


def emit(data: dict) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def root_path(value: str) -> Path:
    return Path(value).expanduser().resolve()


def parse_day(value: str | None, root: Path | None = None) -> date:
    if value:
        return date.fromisoformat(value)
    tz_name = "local"
    if root:
        config_file = root / "config.json"
        if config_file.exists():
            try:
                tz_name = json.loads(config_file.read_text(encoding="utf-8")).get("timezone", "local")
            except (json.JSONDecodeError, OSError):
                pass
    if tz_name != "local" and ZoneInfo is not None:
        try:
            return datetime.now(ZoneInfo(tz_name)).date()
        except Exception:
            pass
    return datetime.now().astimezone().date()


def write_if_absent(path: Path, content: str = "") -> bool:
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return True


def command_init(args: argparse.Namespace) -> int:
    root = root_path(args.root)
    created = []
    if not root.exists():
        root.mkdir(parents=True)
        created.append(str(root))
    for name in (
        "profile", "inbox", "notes", "daily", "weekly", "memory", "archive", "state", "runtime"
    ):
        path = root / name
        if not path.exists():
            path.mkdir(parents=True)
            created.append(str(path) + "/")

    files = {
        "config.json": json.dumps(
            {
                "schema_version": SCHEMA_VERSION,
                "display_name": "破万卷",
                "created_at": datetime.now(timezone.utc).isoformat(),
                "timezone": args.timezone,
                "week_convention": "ISO-8601",
                "daily_reminder": "22:00",
                "weekly_review": "Sunday 22:15",
                "feed_format": "zip",
                "daily_loop": {
                    "enabled": False,
                    "started_at": None,
                    "stopped_at": None,
                    "reminder_time": "22:00",
                    "reminder_channel": None,
                },
                "profile_confirmed": False,
                "profile_confirmed_at": None,
            },
            ensure_ascii=False,
            indent=2,
        ) + "\n",
        "profile/self.md": "# 我是谁\n\n> 仅记录用户确认的事实、角色与现实约束，并注明来源和日期。\n",
        "profile/goals.md": "# 目标与长期主题\n\n## 未来90天\n\n## 长期主题\n",
        "profile/preferences.md": "# 已确认偏好\n\n> 保存可观察、可评测的规则，不保存空泛人格标签。\n",
        "profile/evaluation.jsonl": "",
        "profile/revisions.jsonl": "",
        "state/ingest-log.jsonl": "",
    }
    for relative, content in files.items():
        path = root / relative
        if write_if_absent(path, content):
            created.append(str(path))

    emit({
        "ok": True,
        "root": str(root),
        "created": created,
        "already_present": not created,
        "next": "数据目录已就绪（存放目录由使用者选定）。经用户确认后执行 confirm-profile；启动每日循环用 start-daily。",
    })
    return 0


def command_confirm_profile(args: argparse.Namespace) -> int:
    root = root_path(args.root)
    config_file = root / "config.json"
    if not config_file.exists():
        raise FileNotFoundError(f"找不到 {config_file}，请先执行 init。")
    config = json.loads(config_file.read_text(encoding="utf-8"))
    config["profile_confirmed"] = True
    config["profile_confirmed_at"] = datetime.now(timezone.utc).isoformat()
    config_file.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    emit({"ok": True, "profile_confirmed": True, "config": str(config_file)})
    return 0


DAILY_LOOP_DEFAULTS = {
    "enabled": False,
    "started_at": None,
    "stopped_at": None,
    "reminder_time": "22:00",
    "reminder_channel": None,
}


def load_config(root: Path) -> dict:
    config_file = root / "config.json"
    if not config_file.exists():
        raise FileNotFoundError(f"找不到 {config_file}，请先执行 init。")
    return json.loads(config_file.read_text(encoding="utf-8"))


def save_config(root: Path, config: dict) -> None:
    (root / "config.json").write_text(
        json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def daily_loop_state(config: dict) -> dict:
    state = dict(DAILY_LOOP_DEFAULTS)
    state.update(config.get("daily_loop") or {})
    return state


def command_start_daily(args: argparse.Namespace) -> int:
    """记录用户明确选择加入每日循环。只写本地配置，不创建任何系统任务。"""
    root = root_path(args.root)
    config = load_config(root)
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", args.reminder_time):
        raise ValueError("提醒时间须为 HH:MM（24 小时制），例如 22:00。")
    loop = daily_loop_state(config)
    already = bool(loop.get("enabled"))
    if not already:
        loop["enabled"] = True
        loop["started_at"] = datetime.now(timezone.utc).isoformat()
        loop["stopped_at"] = None
    loop["reminder_time"] = args.reminder_time
    if args.reminder_channel:
        loop["reminder_channel"] = args.reminder_channel
    config["daily_loop"] = loop
    config.setdefault("feed_format", "zip")
    save_config(root, config)
    emit({
        "ok": True,
        "already_enabled": already,
        "daily_loop": loop,
        "reminder_installed": False,
        "config": str(root / "config.json"),
        "next": "已记录选择加入。本命令不创建任何系统任务；22:00 提醒须另行经用户确认后，用宿主定时能力或 scripts/windows-reminder.ps1 安装。",
    })
    return 0


def command_stop_daily(args: argparse.Namespace) -> int:
    """停止每日循环。不删除个人数据，也不自动卸载已安装的提醒。"""
    root = root_path(args.root)
    config = load_config(root)
    loop = daily_loop_state(config)
    loop["enabled"] = False
    loop["stopped_at"] = datetime.now(timezone.utc).isoformat()
    config["daily_loop"] = loop
    save_config(root, config)
    emit({
        "ok": True,
        "daily_loop": loop,
        "reminder_installed": False,
        "next": "已停止每日循环；个人数据未删除。若此前安装过提醒，请经用户确认后用宿主定时能力或 windows-reminder.ps1 -Uninstall 移除。",
    })
    return 0


def read_jsonl(path: Path) -> list[dict]:
    records = []
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return records


def append_raw_record(root: Path, day: date, raw: str, origin: str) -> tuple[bool, dict]:
    """原样追加一份文字记录并按 SHA-256 去重。返回（是否重复, 事件）。"""
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    log_file = root / "state" / "ingest-log.jsonl"
    if any(
        item.get("sha256") == digest and item.get("kind", "text") == "text"
        for item in read_jsonl(log_file)
    ):
        return True, {"sha256": digest}
    inbox = root / "inbox" / f"{day.isoformat()}.md"
    with inbox.open("a", encoding="utf-8", newline="\n") as handle:
        if inbox.exists() and inbox.stat().st_size > 0:
            handle.write("\n\n---\n\n")
        handle.write(raw.rstrip() + "\n")
    event = {
        "kind": "text",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "date": day.isoformat(),
        "sha256": digest,
        "bytes": len(raw.encode("utf-8")),
        "origin": origin,
        "path": str(inbox),
    }
    with log_file.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(event, ensure_ascii=False) + "\n")
    return False, event


def command_ingest(args: argparse.Namespace) -> int:
    root = root_path(args.root)
    if not (root / "config.json").exists():
        raise FileNotFoundError("数据目录尚未初始化，请先执行 init。")
    day = parse_day(args.date)
    if args.file:
        raw = Path(args.file).expanduser().resolve().read_text(encoding="utf-8-sig")
        origin = str(Path(args.file).expanduser().resolve())
    else:
        raw = args.text
        origin = "command-line text"
    if not raw.strip():
        raise ValueError("原始记录为空，未写入。")
    duplicate, event = append_raw_record(root, day, raw, origin)
    if duplicate:
        emit({"ok": True, "duplicate": True, "sha256": event["sha256"], "message": "相同内容已归档，本次跳过。"})
        return 0
    emit({"ok": True, "duplicate": False, **event})
    return 0


# ---- 每日投喂 zip 摄入：归档 → 安全解压 → 文字原样落盘 → 拆条生成清单 ----

URL_RE = re.compile(r"https?://[^\s\]\)<>\"'，。；、]+")
MSG_HEADER_RE = re.compile(r"^\*\*(?P<sender>.+?)\*\*\s*·\s*(?P<time>.+?)\s*$")
REL_TIME_RE = re.compile(
    r"^(?:(?:昨天|前天|今天|明天)\s*\d{1,2}:\d{2}|(?:昨天|前天|今天|明天)"
    r"|\d{4}-\d{2}-\d{2}(?:\s+\d{1,2}:\d{2})?|星期[一二三四五六日天](?:\s*\d{1,2}:\d{2})?|\d{1,2}:\d{2})$"
)
LINK_LINE_RE = re.compile(r"^\[链接\]\s*(?P<title>.*?)\s*(?P<url>https?://\S+)\s*$")
IMG_MARK_RE = re.compile(r"^\[图片\]\s*(?P<name>.+?)\s*$")
EMBED_RE = re.compile(r"!\[\[(?P<path>[^\]]+)\]\]")
FRONTMATTER_RE = re.compile(r"\A---\r?\n.*?\r?\n---\r?\n", re.DOTALL)
TEXT_SUFFIXES = {".md", ".txt"}


def classify_url(value: str) -> str:
    low = value.lower()
    if "mp.weixin.qq.com" in low:
        return "公众号图文/纯图" if "t=pages/image_detail" in low else "公众号文章"
    if "bilibili.com" in low or "b23.tv" in low:
        return "B站视频"
    if "channels.weixin.qq.com" in low:
        return "视频号"
    if "zhihu.com" in low:
        return "知乎"
    if "news.futunn.com" in low:
        return "其他图文"
    if "github.io" in low:
        return "个人网页"
    if "jyywiki.cn" in low:
        return "课程主页"
    return "网页链接"


def classify_path(value: str) -> str:
    suffix = Path(value).suffix.lower()
    if suffix in {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"}:
        return "贴图"
    if suffix == ".pdf":
        return "书PDF"
    if suffix == ".epub":
        return "书EPUB"
    if suffix == ".zip":
        return "嵌套归档"
    if suffix in {".mp4", ".mov", ".mkv", ".webm"}:
        return "视频文件"
    return "文件"


def parse_messages(text: str, source_file: str) -> list[dict]:
    """把一份聊天文字记录拆成条目（不含 id）。

    规则：导出 frontmatter、标题行与引用行视为脚手架跳过；
    「**昵称** · 时间」头、独立时间行（含 昨天HH:MM）或整行裸 URL 开启一条新消息；
    其余行并入当前消息。消息内每个 URL 独立成条，[图片]/![[…]] 成贴图条，
    去掉 URL 与标记后仍有文字则另成一条随笔。混合消息因此拆为链接＋随笔。
    """
    text = FRONTMATTER_RE.sub("", text, count=1)
    messages: list[dict] = []
    current: dict | None = None
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or stripped.startswith(">"):
            continue
        header = MSG_HEADER_RE.match(stripped)
        if header:
            current = {"time": header.group("time"), "lines": []}
            messages.append(current)
            continue
        if REL_TIME_RE.match(stripped):
            current = {"time": stripped, "lines": []}
            messages.append(current)
            continue
        if URL_RE.fullmatch(stripped):
            current = {"time": None, "lines": [stripped]}
            messages.append(current)
            continue
        if current is None:
            current = {"time": None, "lines": []}
            messages.append(current)
        current["lines"].append(line)

    items: list[dict] = []
    for message in messages:
        body = "\n".join(message["lines"]).strip()
        if not body:
            continue
        mtime = message["time"]
        embeds = EMBED_RE.findall(body)
        markers = IMG_MARK_RE.findall(body)
        cleaned = "\n".join(
            line for line in body.splitlines()
            if not EMBED_RE.search(line.strip()) and not IMG_MARK_RE.match(line.strip())
        ).strip()
        image_paths = list(dict.fromkeys(embeds))
        for name in markers:
            if not any(name in path for path in image_paths):
                image_paths.append(f"附件/{name}")
        for path in image_paths:
            items.append({
                "type": "image", "carrier": classify_path(path), "title": "",
                "path": path, "message_time": mtime, "source_file": source_file,
            })
        urls = list(dict.fromkeys(URL_RE.findall(cleaned)))
        if urls:
            titles = {}
            for line in cleaned.splitlines():
                match = LINK_LINE_RE.match(line.strip())
                if match:
                    titles[match.group("url")] = match.group("title")
            for url in urls:
                items.append({
                    "type": "link", "carrier": classify_url(url), "title": titles.get(url, ""),
                    "url": url, "message_time": mtime, "source_file": source_file,
                })
            residual_lines = []
            for line in cleaned.splitlines():
                stripped = line.strip()
                if LINK_LINE_RE.match(stripped) or URL_RE.fullmatch(stripped):
                    continue
                residual_lines.append(URL_RE.sub("", line))
            residual = re.sub(r"\n{3,}", "\n\n", "\n".join(residual_lines)).strip()
            if residual:
                items.append({
                    "type": "note", "carrier": "随笔", "title": "",
                    "text": residual, "message_time": mtime, "source_file": source_file,
                })
        elif cleaned:
            items.append({
                "type": "note", "carrier": "随笔", "title": "",
                "text": cleaned, "message_time": mtime, "source_file": source_file,
            })
    return items


def command_ingest_zip(args: argparse.Namespace) -> int:
    """归档每日投喂 zip 到当天专用文件夹，安全解压、文字原样落盘并拆条生成清单。"""
    root = root_path(args.root)
    if not (root / "config.json").exists():
        raise FileNotFoundError("数据目录尚未初始化，请先执行 init。")
    zip_path = Path(args.zip).expanduser().resolve()
    if not zip_path.is_file():
        raise FileNotFoundError(f"找不到投喂 zip：{zip_path}")
    day = parse_day(args.date, root)
    data = zip_path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    log_file = root / "state" / "ingest-log.jsonl"
    if any(entry.get("kind") == "zip" and entry.get("sha256") == digest for entry in read_jsonl(log_file)):
        emit({"ok": True, "duplicate": True, "sha256": digest, "message": "相同 zip 已归档，本次跳过。"})
        return 0

    day_dir = root / "inbox" / day.isoformat()
    extract_dir = day_dir / "解压"
    extract_dir.mkdir(parents=True, exist_ok=True)
    archive_path = day_dir / zip_path.name
    if not archive_path.exists():
        archive_path.write_bytes(data)

    skipped: list[str] = []
    extracted: list[str] = []
    base = extract_dir.resolve()
    with zipfile.ZipFile(zip_path) as handle:
        for info in handle.infolist():
            if info.is_dir():
                continue
            target = (extract_dir / info.filename).resolve()
            if not target.is_relative_to(base):  # 防 zip-slip：越界条目一律跳过
                skipped.append(info.filename)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(handle.read(info))
            extracted.append(target.relative_to(base).as_posix())

    items_file = root / "state" / f"items-{day.isoformat()}.jsonl"
    existing_items = read_jsonl(items_file)
    seq = len(existing_items)
    new_items: list[dict] = []
    text_files: list[str] = []
    text_paths = sorted(
        path for path in extract_dir.rglob("*")
        if path.is_file() and path.suffix.lower() in TEXT_SUFFIXES
    )
    for path in text_paths:
        raw = path.read_text(encoding="utf-8-sig")
        rel = path.relative_to(extract_dir).as_posix()
        text_files.append(rel)
        append_raw_record(root, day, raw, origin=str(path))
        for item in parse_messages(raw, rel):
            seq += 1
            item["id"] = f"{day.strftime('%Y%m%d')}-{seq:03d}"
            new_items.append(item)

    referenced = {normalize_path(item["path"]) for item in new_items + existing_items if item.get("path")}
    other_paths = sorted(
        path for path in extract_dir.rglob("*")
        if path.is_file() and path.suffix.lower() not in TEXT_SUFFIXES
    )
    for path in other_paths:
        rel = path.relative_to(extract_dir).as_posix()
        norm = normalize_path(rel)
        if norm in referenced or any(norm.endswith("/" + ref) or ref.endswith("/" + norm) for ref in referenced):
            continue
        seq += 1
        new_items.append({
            "id": f"{day.strftime('%Y%m%d')}-{seq:03d}", "type": "file",
            "carrier": classify_path(rel), "title": path.name, "path": rel,
            "message_time": None, "source_file": rel,
        })

    if new_items:
        with items_file.open("a", encoding="utf-8", newline="\n") as handle:
            for item in new_items:
                handle.write(json.dumps(item, ensure_ascii=False) + "\n")

    event = {
        "kind": "zip",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "date": day.isoformat(),
        "sha256": digest,
        "bytes": len(data),
        "origin": str(zip_path),
        "archive_path": str(archive_path),
        "extracted_count": len(extracted),
        "skipped": skipped,
        "text_files": text_files,
        "items_file": str(items_file),
        "item_count": len(new_items),
    }
    with log_file.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(event, ensure_ascii=False) + "\n")
    emit({"ok": True, "duplicate": False, **event})
    return 0


def normalize_url(value: str) -> str:
    """统一协议、域名大小写、首尾空白与锚点；路径和查询参数原样保留。"""
    text = value.strip()
    try:
        parts = urlsplit(text)
        path = "" if parts.path == "/" else parts.path
        return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, parts.query, ""))
    except ValueError:
        return text


def normalize_path(value: str) -> str:
    """按 Windows 习惯比较附件路径：不区分大小写，统一分隔符。"""
    return value.strip().replace("\\", "/").rstrip("/").lower()


def item_key(item: dict) -> tuple[str, str] | None:
    """返回（键类型, 规范化键）。优先用链接，其次文字，最后附件路径；都没有则返回 None。"""
    if str(item.get("url", "")).strip():
        return "url", normalize_url(str(item["url"]))
    if str(item.get("text", "")).strip():
        compact = re.sub(r"\s+", "", str(item["text"]))
        return "text", hashlib.sha256(compact.encode("utf-8")).hexdigest()
    if str(item.get("path", "")).strip():
        return "path", normalize_path(str(item["path"]))
    return None


def command_dedupe_items(args: argparse.Namespace) -> int:
    path = Path(args.file).expanduser().resolve()
    log_file = None
    day = None
    if args.root:
        log_file = root_path(args.root) / "state" / "item-log.jsonl"
        day = parse_day(None, root_path(args.root))
    try:
        items = []
        for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), start=1):
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"第 {number} 行不是合法 JSON：{exc.msg}") from exc
            if not isinstance(item, dict) or not str(item.get("id", "")).strip():
                raise ValueError(f"第 {number} 行缺少非空的 id。")
            items.append(item)

        seen: dict[tuple[str | None, str | None], str] = {}
        if log_file and log_file.exists():
            for line in log_file.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                seen[(record.get("key_kind"), record.get("key"))] = record.get("id")

        unique_ids, duplicates, new_records = [], [], []
        recorded_at = datetime.now(timezone.utc).isoformat()
        for item in items:
            key = item_key(item)
            if key is None:  # 没有可比较的内容：保留，不参与去重
                unique_ids.append(item["id"])
                continue
            if key in seen:
                duplicates.append({"id": item["id"], "first_id": seen[key], "key_kind": key[0]})
                continue
            seen[key] = item["id"]
            unique_ids.append(item["id"])
            new_records.append({
                "key_kind": key[0],
                "key": key[1],
                "id": item["id"],
                "date": day.isoformat() if day else None,
                "recorded_at": recorded_at,
            })

        committed = False
        if args.commit and log_file and new_records:
            log_file.parent.mkdir(parents=True, exist_ok=True)
            with log_file.open("a", encoding="utf-8", newline="\n") as handle:
                for record in new_records:
                    handle.write(json.dumps(record, ensure_ascii=False) + "\n")
            committed = True
    except (OSError, ValueError) as exc:
        emit({"ok": False, "error": str(exc), "file": str(path)})
        return 1

    emit({
        "ok": True,
        "file": str(path),
        "total": len(items),
        "unique_count": len(unique_ids),
        "duplicate_count": len(duplicates),
        "unique_ids": unique_ids,
        "duplicates": duplicates,
        "committed": committed,
        "log": str(log_file) if args.commit and log_file else None,
        "rule": "同一 URL（忽略域名大小写与锚点）、去除空白后相同的文字、同一附件路径只算一条；默认只检查不写入。",
    })
    return 0


def week_info(day: date, root: Path | None = None) -> dict:
    iso = day.isocalendar()
    monday = day - timedelta(days=day.weekday())
    sunday = monday + timedelta(days=6)
    label = f"{iso.year}-W{iso.week:02d}"
    result = {
        "ok": True,
        "date": day.isoformat(),
        "iso_year": iso.year,
        "iso_week": iso.week,
        "label": label,
        "start": monday.isoformat(),
        "end": sunday.isoformat(),
    }
    if root:
        result["weekly_path"] = str(root / "weekly" / f"{label}.md")
        result["daily_paths"] = [
            str(root / "daily" / f"{(monday + timedelta(days=i)).isoformat()}.md")
            for i in range(7)
        ]
    return result


def command_week(args: argparse.Namespace) -> int:
    root = root_path(args.root) if args.root else None
    emit(week_info(parse_day(args.date, root), root))
    return 0


def command_validate_daily(args: argparse.Namespace) -> int:
    path = Path(args.file).expanduser().resolve()
    text = path.read_text(encoding="utf-8-sig")
    body = re.split(r"\r?\n---\r?\n", text, maxsplit=1)[0]
    count = len(re.sub(r"\s+", "", body))
    too_long = count > args.limit
    emit({
        "ok": not too_long,
        "file": str(path),
        "count_non_whitespace": count,
        "limit": args.limit,
        "remaining": args.limit - count,
        "rule": "第一个独立 --- 分隔线前的全部非空白字符，含标题；只校验字数，不强制固定小节。",
    })
    if too_long:
        return 2
    return 0


def command_status(args: argparse.Namespace) -> int:
    root = root_path(args.root)
    day = parse_day(args.date, root)
    config_file = root / "config.json"
    config = {}
    if config_file.exists():
        config = json.loads(config_file.read_text(encoding="utf-8"))
    paths = {
        "inbox": root / "inbox" / f"{day.isoformat()}.md",
        "notes": root / "notes" / f"{day.isoformat()}.md",
        "daily": root / "daily" / f"{day.isoformat()}.md",
    }
    emit({
        "ok": config_file.exists(),
        "root": str(root),
        "date": day.isoformat(),
        "profile_confirmed": bool(config.get("profile_confirmed", False)),
        "feed_format": config.get("feed_format", "text"),
        "daily_loop": daily_loop_state(config),
        "files": {name: {"path": str(path), "exists": path.exists()} for name, path in paths.items()},
        "week": week_info(day, root),
    })
    return 0 if config_file.exists() else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="破万卷本地数据工具")
    sub = parser.add_subparsers(dest="command", required=True)

    init = sub.add_parser("init", help="初始化个人数据目录，不覆盖已有文件")
    init.add_argument("--root", required=True)
    init.add_argument("--timezone", default="local")
    init.set_defaults(func=command_init)

    confirm = sub.add_parser("confirm-profile", help="在用户明确确认后标记档案可用")
    confirm.add_argument("--root", required=True)
    confirm.set_defaults(func=command_confirm_profile)

    start = sub.add_parser("start-daily", help="记录用户明确选择加入每日循环；不创建系统任务")
    start.add_argument("--root", required=True)
    start.add_argument("--reminder-time", default="22:00", help="HH:MM，默认 22:00")
    start.add_argument(
        "--reminder-channel",
        choices=["host", "windows-native", "none"],
        default=None,
        help="计划使用的提醒通道；仅记录意向，不代表已安装",
    )
    start.set_defaults(func=command_start_daily)

    stop = sub.add_parser("stop-daily", help="停止每日循环；不删除个人数据，不自动卸载提醒")
    stop.add_argument("--root", required=True)
    stop.set_defaults(func=command_stop_daily)

    ingest = sub.add_parser("ingest", help="原样追加一份记录并按 SHA-256 去重")
    ingest.add_argument("--root", required=True)
    ingest.add_argument("--date", help="YYYY-MM-DD，默认按配置时区取当天")
    source = ingest.add_mutually_exclusive_group(required=True)
    source.add_argument("--file")
    source.add_argument("--text")
    ingest.set_defaults(func=command_ingest)

    ingest_zip = sub.add_parser("ingest-zip", help="归档并安全解压每日投喂 zip，拆条生成条目清单")
    ingest_zip.add_argument("--root", required=True)
    ingest_zip.add_argument("--zip", required=True, help="每日微信聊天导出 zip 的路径")
    ingest_zip.add_argument("--date", help="YYYY-MM-DD，默认按配置时区取当天")
    ingest_zip.set_defaults(func=command_ingest_zip)

    dedupe = sub.add_parser("dedupe-items", help="按链接、文字或附件路径做条目级去重")
    dedupe.add_argument("--file", required=True, help="条目清单 JSONL：每行含 id，以及 url、text、path 之一")
    dedupe.add_argument("--root", help="可选数据目录：读取历史去重记录，配合 --commit 追加")
    dedupe.add_argument("--commit", action="store_true", help="把首次出现的条目写入 state/item-log.jsonl")
    dedupe.set_defaults(func=command_dedupe_items)

    week = sub.add_parser("week", help="计算 ISO-8601 周标签与起止日期")
    week.add_argument("--date", help="YYYY-MM-DD，默认按配置时区取当天")
    week.add_argument("--root", help="可选数据目录，用于返回对应文件路径和时区")
    week.set_defaults(func=command_week)

    validate = sub.add_parser("validate-daily", help="校验每日正文非空白字符数（只校字数，不强制小节）")
    validate.add_argument("--file", required=True)
    validate.add_argument("--limit", type=int, default=DAILY_LIMIT)
    validate.set_defaults(func=command_validate_daily)

    status = sub.add_parser("status", help="检查当天文件、档案确认状态和周信息")
    status.add_argument("--root", required=True)
    status.add_argument("--date", help="YYYY-MM-DD，默认按配置时区取当天")
    status.set_defaults(func=command_status)
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        return args.func(args)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        emit({"ok": False, "error": str(exc)})
        return 1


if __name__ == "__main__":
    sys.exit(main())
