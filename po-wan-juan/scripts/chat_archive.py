#!/usr/bin/env python3
"""聊天记录落盘存档（v1.0.0 第3轮 t44u＋t46u，纯标准库）。

职责：
- 粘贴路径输入：去引号/规范化/校验（存在、是文件、.zip、合法 zip）。
- 落盘存档：复制原 zip（保留原名＋哈希前缀防冲突）到存档目录；源路径只读，
  绝不移动/删除/改写源文件。
- 消息级去重（t46u）：消息键 =（发送者/聊天标识, 时间戳[取源里最细精度],
  规范化内容[含附件名序号规范化]）＋同一导出内同键出现序号。只写入新消息；
  时间戳不同的相同内容不是重复；全重复不写文件（all duplicate）。
- 智能重命名：新消息文件按 min~max 命名《YYYY-MM-DD HHMM~YYYY-MM-DD HHMM》，
  扩展名保留；重名加 -2/-3；解析不出时间→整文件哈希去重＋保留原名＋标记。
- 附件：按内容 SHA-256 去重，只复制新附件（导出文件名尾序号 _n 不同不影响）。
- 索引 _存档索引.md：文件表（覆盖起止/新增/跳过/来源zip/哈希前缀/状态）＋
  合并覆盖范围、间隙 gap、重叠 overlap 摘要＋最近入档记录（含「已存在，跳过」）。
- 幂等：同 zip SHA-256 再次入档直接跳过并记录；键库/附件库/入档记录均为
  追加式 JSONL，只含哈希＋时间＋计数，不含聊天正文，且全部在仓库外。

存档目录布局：
    <archive_dir>/
        原始zip/<原名>__<sha8>.zip
        聊天记录/《YYYY-MM-DD HHMM~YYYY-MM-DD HHMM》.txt|.md|…
        附件/<原名>（重名不同内容加 __<sha8>）
        _消息键库.jsonl  _附件库.jsonl  _入档记录.jsonl  _存档索引.md
"""

from __future__ import annotations

import csv
import hashlib
import html as html_lib
import io
import json
import os
import re
import time
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

VERSION = "1.1.0"
# 产品默认存档目录不写死在仓库里（隐私边界：仓库不含个人绝对路径）。
# 每用户默认文件：%LOCALAPPDATA%\PoWanJuan\archive-dir.txt（仓库外，一行路径）；
# 也可由数据目录 config.archive_dir 或 CLI --archive-dir 指定/覆盖。
USER_DEFAULT_FILE = Path("PoWanJuan") / "archive-dir.txt"
TEXT_SUFFIXES = {".md", ".txt", ".html", ".csv"}
ZIP_NAME_DATE_RE = re.compile(r"(20\d{2})(\d{2})(\d{2})")

MSG_HEADER_RE = re.compile(r"^\*\*(?P<sender>.+?)\*\*\s*·\s*(?P<time>.+?)\s*$")
URL_LINE_RE = re.compile(r"https?://\S+")
FRONTMATTER_RE = re.compile(r"\A---\r?\n.*?\r?\n---\r?\n", re.DOTALL)
ZERO_WIDTH = "\u200b\u200c\u200d\u2060\ufeff"

# 时间格式（按样本归纳＋任务书列举兼容）：(正则, 是否缺完整日期需推断)
TIME_PATTERNS: list[tuple[re.Pattern, bool]] = [
    (re.compile(r"(?P<y>\d{4})年(?P<m>\d{1,2})月(?P<d>\d{1,2})日\s*(?P<H>\d{1,2}):(?P<M>\d{2})(?::(?P<S>\d{2}))?"), False),
    (re.compile(r"(?P<y>\d{4})[-/](?P<m>\d{1,2})[-/](?P<d>\d{1,2})[ T]+(?P<H>\d{1,2}):(?P<M>\d{2})(?::(?P<S>\d{2}))?"), False),
    (re.compile(r"(?P<m>\d{1,2})月(?P<d>\d{1,2})日\s*(?P<H>\d{1,2}):(?P<M>\d{2})(?::(?P<S>\d{2}))?"), True),
    (re.compile(r"(?P<rel>昨天|前天|今天|明天)\s*(?P<H>\d{1,2}):(?P<M>\d{2})(?::(?P<S>\d{2}))?"), True),
    (re.compile(r"星期(?P<wd>[一二三四五六日天])\s*(?P<H>\d{1,2}):(?P<M>\d{2})(?::(?P<S>\d{2}))?"), True),
    (re.compile(r"(?P<H>\d{1,2}):(?P<M>\d{2})(?::(?P<S>\d{2}))?"), True),
]
WEEKDAY_MAP = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}


# ---- 路径输入 ----

def default_archive_dir() -> Path | None:
    """每用户默认存档目录（仓库外的一行路径文件）；未设置返回 None。"""
    base = os.environ.get("LOCALAPPDATA")
    if not base:
        return None
    config_file = Path(base) / USER_DEFAULT_FILE
    if config_file.is_file():
        text = config_file.read_text(encoding="utf-8-sig").strip()
        if text:
            return Path(text).expanduser().resolve()
    return None


def require_archive_dir(value: str | None) -> Path:
    archive_dir = Path(value).expanduser().resolve() if value else default_archive_dir()
    if archive_dir is None:
        raise ValueError(
            "存档目录未设置：请用 --archive-dir 指定，或在数据目录 config.json 设 archive_dir，"
            r"或写入 %LOCALAPPDATA%\PoWanJuan\archive-dir.txt（一行路径，仓库外）。"
        )
    return archive_dir


def clean_input_path(value: str) -> Path:
    """用户在聊天里贴的路径：去成对引号（中英文均可）、去首尾空白、规范化。"""
    if value is None:
        raise ValueError("路径为空：请贴一个存在的 .zip 文件路径。")
    text = str(value).strip()
    pairs = {"\"": "\"", "'": "'", "“": "”", "‘": "’"}
    while len(text) >= 2 and text[0] in pairs and text[-1] == pairs[text[0]]:
        text = text[1:-1].strip()
    if not text:
        raise ValueError("路径为空：请贴一个存在的 .zip 文件路径。")
    return Path(text).expanduser().resolve()


def validate_zip_path(path: Path) -> None:
    if not path.exists():
        raise FileNotFoundError(f"路径不存在：{path}")
    if path.is_dir():
        raise ValueError(f"路径是目录而不是 zip 文件：{path}")
    if path.suffix.lower() != ".zip":
        raise ValueError(f"不是 .zip 文件（扩展名 {path.suffix or '无'}）：{path.name}")
    if not zipfile.is_zipfile(path):
        raise ValueError(f"文件不是合法 zip（无法打开）：{path.name}")


def zip_anchor_date(zip_path: Path, fallback: date) -> date:
    """缺年份/相对时间用 zip 文件名日期推断；文件名无日期则用投喂日。"""
    match = ZIP_NAME_DATE_RE.search(zip_path.name)
    if match:
        try:
            return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except ValueError:
            pass
    return fallback


# ---- 时间解析 ----

def resolve_time(raw: str, anchor: date) -> tuple[datetime | None, bool]:
    """返回 (本地时间 datetime, 是否经推断)。解析失败返回 (None, False)。"""
    text = raw.strip()
    for pattern, inferred in TIME_PATTERNS:
        match = pattern.fullmatch(text)
        if not match:
            continue
        groups = match.groupdict()
        hour, minute = int(groups["H"]), int(groups["M"])
        second = int(groups["S"]) if groups.get("S") else 0
        if hour > 23 or minute > 59 or second > 59:
            return None, False
        try:
            if groups.get("y"):
                day = date(int(groups["y"]), int(groups["m"]), int(groups["d"]))
                return datetime(day.year, day.month, day.day, hour, minute, second), False
            if groups.get("rel"):
                offset = {"今天": 0, "昨天": -1, "前天": -2, "明天": 1}[groups["rel"]]
                day = anchor + timedelta(days=offset)
                return datetime(day.year, day.month, day.day, hour, minute, second), True
            if groups.get("wd") is not None:
                target = WEEKDAY_MAP[groups["wd"]]
                day = anchor - timedelta(days=(anchor.weekday() - target) % 7)
                return datetime(day.year, day.month, day.day, hour, minute, second), True
            if groups.get("m") and groups.get("d"):
                month, dom = int(groups["m"]), int(groups["d"])
                day = date(anchor.year, month, dom)
                if day > anchor + timedelta(days=1):  # 跨年：取上一年
                    day = date(anchor.year - 1, month, dom)
                return datetime(day.year, day.month, day.day, hour, minute, second), True
            # 裸 HH:MM[:SS]：日期取锚定日
            return datetime(anchor.year, anchor.month, anchor.day, hour, minute, second), True
        except ValueError:
            return None, False
    return None, False


def time_key_string(dt: datetime, raw: str) -> str:
    """键内时间戳取源里最细精度：源含秒则到秒，否则到分钟。"""
    base = dt.strftime("%Y-%m-%d %H:%M")
    return base + dt.strftime(":%S") if re.search(r":\d{2}:\d{2}\s*$", raw.strip()) else base


# ---- 内容规范化与消息键 ----

def normalize_content(text: str) -> str:
    """去首尾空白、统一全半角空白、去零宽字符；附件导出序号 _n 规范化。"""
    text = text.translate({ord(ch): None for ch in ZERO_WIDTH})
    text = text.replace("\u3000", " ").replace("\u00a0", " ")
    text = re.sub(r"\s+", " ", text).strip()

    def strip_export_ordinal(match: re.Match) -> str:
        return re.sub(r"_\d+(\.[A-Za-z0-9]{2,5})", r"\1", match.group(0))

    text = re.sub(r"\[图片\][^\n]*", strip_export_ordinal, text)
    text = re.sub(r"!\[\[[^\]]+\]\]", strip_export_ordinal, text)
    return text


def message_key_hash(identity: str, time_str: str, content_norm: str) -> str:
    payload = "\x1f".join((identity, time_str, content_norm))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# ---- 消息结构解析 ----

def _is_time_line(text: str) -> bool:
    return any(pattern.fullmatch(text) for pattern, _ in TIME_PATTERNS)


def parse_chat_messages(text: str, fallback_identity: str, anchor: date) -> list[dict]:
    """把聊天文本拆成消息块（发送者行＋时间行＋体，或 md 消息头，或裸URL块）。

    块内行原样保留（含空行），重建存档文件后与既有 parse_messages 拆条等价。
    文件级脚手架（frontmatter、标题、引用行）不进消息块。
    """
    text = FRONTMATTER_RE.sub("", text, count=1)
    lines = text.splitlines()
    starts: list[dict] = []
    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            continue
        header = MSG_HEADER_RE.match(stripped)
        if header:
            starts.append({"time_idx": i, "sender_idx": None,
                           "sender": header.group("sender"), "time_raw": header.group("time")})
            continue
        if not _is_time_line(stripped):
            continue
        # 裸 HH:MM 只有在块首（前一行空/文件头）才视为时间行，避免误吞正文
        bare = re.fullmatch(r"\d{1,2}:\d{2}(?::\d{2})?", stripped)
        if bare and i > 0 and lines[i - 1].strip():
            continue
        sender_idx, sender = None, None
        if i > 0 and lines[i - 1].strip() and (i - 2 < 0 or not lines[i - 2].strip()):
            prev = lines[i - 1].strip()
            if (not _is_time_line(prev) and not MSG_HEADER_RE.match(prev)
                    and not URL_LINE_RE.fullmatch(prev)
                    and not prev.startswith(("#", ">"))):
                sender_idx, sender = i - 1, prev
        starts.append({"time_idx": i, "sender_idx": sender_idx,
                       "sender": sender, "time_raw": stripped})

    messages: list[dict] = []
    covered = set()
    for order, start in enumerate(starts):
        begin = start["sender_idx"] if start["sender_idx"] is not None else start["time_idx"]
        if order + 1 < len(starts):
            nxt = starts[order + 1]
            end = nxt["sender_idx"] if nxt["sender_idx"] is not None else nxt["time_idx"]
        else:
            end = len(lines)
        block = lines[begin:end]
        while block and not block[-1].strip():
            block.pop()
        body = lines[start["time_idx"] + 1:end]
        while body and not body[-1].strip():
            body.pop()
        while body and not body[0].strip():
            body.pop(0)
        dt, inferred = resolve_time(start["time_raw"], anchor)
        messages.append({
            "sender": start["sender"], "time_raw": start["time_raw"],
            "dt": dt, "inferred": inferred, "body_lines": body,
            "block_lines": block, "begin": begin,
        })
        covered.update(range(begin, end))

    # 未覆盖的非空行块：裸 URL / 无时间消息（保留原行，重建后拆条等价）
    i = 0
    while i < len(lines):
        if i in covered or not lines[i].strip():
            i += 1
            continue
        j = i
        block = []
        while j < len(lines) and lines[j].strip():
            block.append(lines[j])
            covered.add(j)
            j += 1
        first = block[0].strip()
        if first.startswith(("#", ">")):
            i = j
            continue  # 文件级脚手架
        messages.append({
            "sender": None, "time_raw": None, "dt": None, "inferred": False,
            "body_lines": list(block), "block_lines": block, "begin": i,
        })
        i = j
    messages.sort(key=lambda m: m["begin"])
    return messages


def parse_html_chat(raw: str, fallback_identity: str, anchor: date) -> list[dict]:
    stripped = re.sub(r"(?i)<(script|style)[^>]*>.*?</\1>", "", raw, flags=re.DOTALL)
    stripped = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>|</tr>", "\n", stripped)
    stripped = re.sub(r"<[^>]+>", "", stripped)
    return parse_chat_messages(html_lib.unescape(stripped), fallback_identity, anchor)


def parse_csv_chat(raw: str, fallback_identity: str, anchor: date) -> list[dict]:
    messages: list[dict] = []
    try:
        rows = list(csv.reader(io.StringIO(raw)))
    except csv.Error:
        return []
    for row in rows:
        cells = [c.strip() for c in row if c.strip()]
        if not cells:
            continue
        time_cell = next((c for c in cells if _is_time_line(c)), None)
        if time_cell is None:
            continue
        rest = [c for c in cells if c != time_cell]
        sender = rest[0] if len(rest) > 1 else None
        body = rest[1:] if len(rest) > 1 else rest
        dt, inferred = resolve_time(time_cell, anchor)
        messages.append({
            "sender": sender, "time_raw": time_cell, "dt": dt, "inferred": inferred,
            "body_lines": body, "block_lines": [time_cell] + body, "order": len(messages),
        })
    return messages


def parse_chat_file(raw: str, suffix: str, fallback_identity: str, anchor: date) -> list[dict]:
    if suffix == ".html":
        return parse_html_chat(raw, fallback_identity, anchor)
    if suffix == ".csv":
        return parse_csv_chat(raw, fallback_identity, anchor)
    return parse_chat_messages(raw, fallback_identity, anchor)


# ---- 覆盖范围计算（纯函数，可单测） ----

def merge_intervals(intervals: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    ordered = sorted(intervals, key=lambda iv: (iv[0], iv[1]))
    merged: list[list[datetime]] = []
    for start, end in ordered:
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return [(a, b) for a, b in merged]


def coverage_summary(intervals: list[tuple[datetime, datetime]]) -> dict:
    """合并覆盖、间隙 gap、重叠 overlap（分钟）。重叠=各文件时长和−合并后时长和。"""
    merged = merge_intervals(intervals)
    gaps = [(merged[i][1], merged[i + 1][0]) for i in range(len(merged) - 1)]
    total_minutes = sum((end - start).total_seconds() / 60 for start, end in intervals)
    merged_minutes = sum((end - start).total_seconds() / 60 for start, end in merged)
    return {
        "merged": merged, "gaps": gaps,
        "overlap_minutes": round(total_minutes - merged_minutes, 1),
        "span": (merged[0][0], merged[-1][1]) if merged else None,
        "file_count": len(intervals),
    }


def _fmt(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M")


def _fmt_hhmm(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H%M")


# ---- JSONL 读写 ----

def _decode_chat_bytes(raw: bytes) -> str:
    for enc in ("utf-8-sig", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _read_jsonl(path: Path) -> list[dict]:
    records = []
    if path.exists():
        for line in path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            if line.strip():
                try:
                    item = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(item, dict):
                    records.append(item)
    return records


def _append_jsonl(path: Path, records: list[dict]) -> None:
    if not records:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def load_key_store(archive_dir: Path) -> dict[str, dict]:
    store: dict[str, dict] = {}
    for record in _read_jsonl(archive_dir / "_消息键库.jsonl"):
        key = record.get("k")
        if not key:
            continue
        try:
            count = int(record.get("n", 1))
        except (TypeError, ValueError):
            count = 1
        prior = store.get(key)
        if prior is None or count > prior["n"]:
            store[key] = {"t": record.get("t", ""), "n": count}
    return store


def load_media_store(archive_dir: Path) -> dict[str, dict]:
    store: dict[str, dict] = {}
    for record in _read_jsonl(archive_dir / "_附件库.jsonl"):
        if record.get("h") and record["h"] not in store:
            store[record["h"]] = record
    return store


# ---- 命名 ----

def unique_chat_name(directory: Path, base_name: str, content_sha: str) -> tuple[str, bool]:
    """重名处理：同内容已存在→跳过；不同内容→ -2/-3 后缀。返回(文件名, 是否已存在同内容)。"""
    directory.mkdir(parents=True, exist_ok=True)
    candidate = directory / base_name
    if not candidate.exists():
        return base_name, False
    if hashlib.sha256(candidate.read_bytes()).hexdigest() == content_sha:
        return base_name, True
    stem, suffix = Path(base_name).stem, Path(base_name).suffix
    number = 2
    while True:
        name = f"{stem}-{number}{suffix}"
        candidate = directory / name
        if not candidate.exists():
            return name, False
        if hashlib.sha256(candidate.read_bytes()).hexdigest() == content_sha:
            return name, True
        number += 1


def range_file_name(times: list[datetime], suffix: str) -> str:
    low, high = min(times), max(times)
    return f"《{_fmt_hhmm(low)}~{_fmt_hhmm(high)}》{suffix}"


# ---- 主流程：单 zip 入档 ----

def ingest_zip(zip_path: Path, archive_dir: Path, fallback_day: date | None = None,
               source_label: str | None = None) -> dict:
    """把一个聊天 zip 入档（消息级去重）。源只读：只复制，绝不移动/删除/改写。"""
    started = time.monotonic()
    zip_path = Path(zip_path)
    validate_zip_path(zip_path)
    archive_dir = Path(archive_dir)
    archive_dir.mkdir(parents=True, exist_ok=True)
    data = zip_path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    anchor = zip_anchor_date(zip_path, fallback_day or datetime.now().astimezone().date())
    record_base = {
        "at": datetime.now(timezone.utc).isoformat(),
        "zip_name": zip_path.name, "zip_sha256": digest, "zip_bytes": len(data),
        "source": source_label or str(zip_path), "anchor_date": anchor.isoformat(),
    }

    # 幂等：同 zip SHA-256 已入档 → 跳过并记录（索引注明「已存在，跳过」）
    prior = [r for r in _read_jsonl(archive_dir / "_入档记录.jsonl")
             if r.get("zip_sha256") == digest and r.get("result") != "已存在，跳过"]
    if prior:
        record = {**record_base, "result": "已存在，跳过", "files": [],
                  "new_messages": 0, "duplicate_messages": 0,
                  "attachments": {"new": 0, "dup": 0},
                  "elapsed_seconds": round(time.monotonic() - started, 3)}
        _append_jsonl(archive_dir / "_入档记录.jsonl", [record])
        rebuild_index(archive_dir)
        return record

    key_store = load_key_store(archive_dir)
    media_store = load_media_store(archive_dir)
    key_updates: list[dict] = []
    media_updates: list[dict] = []
    files_meta: list[dict] = []
    chat_dir = archive_dir / "聊天记录"
    zip_dir = archive_dir / "原始zip"
    att_dir = archive_dir / "附件"
    zip_dir.mkdir(parents=True, exist_ok=True)

    # 复制原 zip（保留原名＋哈希前缀防冲突；源只读）
    zip_copy = zip_dir / f"{zip_path.stem}__{digest[:8]}{zip_path.suffix}"
    if not zip_copy.exists():
        zip_copy.write_bytes(data)

    total_new = total_dup = att_new = att_dup = 0
    skipped_unsafe: list[str] = []
    with zipfile.ZipFile(io.BytesIO(data)) as handle:
        for info in handle.infolist():
            if info.is_dir():
                continue
            member = info.filename.replace("\\", "/")
            target = (archive_dir / member).resolve()
            if not target.is_relative_to(archive_dir.resolve()):
                skipped_unsafe.append(member)  # 防 zip-slip：越界条目不入档
                continue
            payload = handle.read(info)
            suffix = Path(member).suffix.lower()
            if suffix not in TEXT_SUFFIXES:
                # 附件：按内容哈希去重，只复制新附件
                media_sha = hashlib.sha256(payload).hexdigest()
                if media_sha in media_store:
                    att_dup += 1
                    continue
                base = Path(member).name
                dest = att_dir / base
                if dest.exists() and hashlib.sha256(dest.read_bytes()).hexdigest() != media_sha:
                    dest = att_dir / f"{Path(base).stem}__{media_sha[:8]}{Path(base).suffix}"
                att_dir.mkdir(parents=True, exist_ok=True)
                if not dest.exists():
                    dest.write_bytes(payload)
                media_store[media_sha] = {"h": media_sha, "name": dest.name}
                media_updates.append({"h": media_sha, "name": dest.name,
                                      "z": digest[:12], "at": record_base["at"]})
                att_new += 1
                continue

            raw = _decode_chat_bytes(payload)
            fallback_identity = f"file:{Path(member).stem}"
            messages = parse_chat_file(raw, suffix, fallback_identity, anchor)
            timed = [m for m in messages if m["dt"] is not None]
            if not timed:
                # 解析不出消息时间结构 → 整文件哈希去重＋保留原名＋标记
                content_sha = hashlib.sha256(payload).hexdigest()
                name, exists = unique_chat_name(chat_dir, Path(member).name, content_sha)
                if not exists:
                    (chat_dir / name).write_bytes(payload)
                files_meta.append({
                    "member": member, "name": name, "status": "时间未解析",
                    "new": 0, "dup": 0, "total": len(messages),
                    "min": None, "max": None, "sha256": content_sha,
                    "year_inferred": False,
                    "archived_path": str(chat_dir / name),
                    "content_exists_skip": exists,
                })
                continue

            counter: dict[str, int] = {}
            new_messages: list[dict] = []
            dup_count = 0
            for message in messages:
                body_text = "\n".join(message["body_lines"])
                content_norm = normalize_content(body_text)
                identity = normalize_content(message["sender"] or "") or fallback_identity
                time_str = time_key_string(message["dt"], message["time_raw"] or "") if message["dt"] else ""
                key = message_key_hash(identity, time_str, content_norm)
                ordinal = counter.get(key, 0) + 1
                counter[key] = ordinal
                known = key_store.get(key)
                if known and ordinal <= known["n"]:
                    dup_count += 1
                    continue
                new_messages.append(message)
                key_store[key] = {"t": time_str, "n": ordinal}
                key_updates.append({"k": key, "t": time_str, "n": ordinal, "z": digest[:12]})

            total_dup += dup_count
            if not new_messages:
                files_meta.append({
                    "member": member, "name": None, "status": "all duplicate",
                    "new": 0, "dup": dup_count, "total": len(messages),
                    "min": None, "max": None, "sha256": None,
                    "year_inferred": False, "archived_path": None,
                })
                continue

            new_times = [m["dt"] for m in new_messages if m["dt"] is not None]
            content = "\n\n".join("\n".join(m["block_lines"]) for m in new_messages) + "\n"
            content_bytes = content.encode("utf-8")
            content_sha = hashlib.sha256(content_bytes).hexdigest()
            base_name = range_file_name(new_times, suffix)
            name, exists = unique_chat_name(chat_dir, base_name, content_sha)
            if not exists:
                (chat_dir / name).write_bytes(content_bytes)
            total_new += len(new_messages)
            files_meta.append({
                "member": member, "name": name,
                "status": "内容已存在，跳过" if exists else "新增",
                "new": len(new_messages), "dup": dup_count, "total": len(messages),
                "min": _fmt(min(new_times)), "max": _fmt(max(new_times)),
                "sha256": content_sha,
                "year_inferred": any(m["inferred"] for m in new_messages),
                "archived_path": str(chat_dir / name),
            })

    _append_jsonl(archive_dir / "_消息键库.jsonl", key_updates)
    _append_jsonl(archive_dir / "_附件库.jsonl", media_updates)
    chat_metas = [f for f in files_meta if f.get("status") != "时间未解析"]
    if chat_metas and all(f["status"] == "all duplicate" for f in chat_metas):
        result = "all duplicate"
    else:
        result = "archived"
    record = {
        **record_base, "result": result, "files": files_meta,
        "new_messages": total_new, "duplicate_messages": total_dup,
        "attachments": {"new": att_new, "dup": att_dup},
        "skipped_unsafe": skipped_unsafe,
        "elapsed_seconds": round(time.monotonic() - started, 3),
    }
    _append_jsonl(archive_dir / "_入档记录.jsonl", [record])
    rebuild_index(archive_dir)
    return record


# ---- 索引 ----

def rebuild_index(archive_dir: Path) -> dict:
    archive_dir = Path(archive_dir)
    records = _read_jsonl(archive_dir / "_入档记录.jsonl")
    files: dict[str, dict] = {}
    intervals: list[tuple[datetime, datetime]] = []
    for record in records:
        for meta in record.get("files", []):
            name = meta.get("name")
            if not name or meta.get("status") == "all duplicate":
                continue
            entry = {**meta, "zip_name": record.get("zip_name"),
                     "zip_sha": (record.get("zip_sha256") or "")[:12]}
            files[name] = entry
    for entry in files.values():
        if entry.get("min") and entry.get("max"):
            try:
                intervals.append((datetime.strptime(entry["min"], "%Y-%m-%d %H:%M"),
                                  datetime.strptime(entry["max"], "%Y-%m-%d %H:%M")))
            except ValueError:
                continue
    summary = coverage_summary(intervals)
    media_count = len(load_media_store(archive_dir))
    key_count = len(load_key_store(archive_dir))

    lines = [
        "# 聊天记录落盘存档索引",
        "",
        f"> 生成时间：{datetime.now().astimezone().strftime('%Y-%m-%d %H:%M:%S')}（本地）。"
        "本索引与键库只含文件名、时间范围、哈希前缀与计数，不含聊天正文。",
        "",
        "## 覆盖范围摘要（跨文件合并）",
        "",
    ]
    if summary["span"]:
        lines.append(f"- 总覆盖：{_fmt(summary['span'][0])} ~ {_fmt(summary['span'][1])}"
                     f"（{len(summary['merged'])} 段合并区间，{summary['file_count']} 个计时文件）")
        for start, end in summary["merged"]:
            lines.append(f"  - 已存档：{_fmt(start)} ~ {_fmt(end)}")
        if summary["gaps"]:
            lines.append(f"- 间隙 gap（{len(summary['gaps'])} 段，尚未有任何文件覆盖）：")
            for start, end in summary["gaps"]:
                hours = (end - start).total_seconds() / 3600
                lines.append(f"  - {_fmt(start)} ~ {_fmt(end)}（约 {hours:.1f} 小时）")
        else:
            lines.append("- 间隙 gap：无（合并区间连续）")
        lines.append(f"- 重叠 overlap：各文件时长合计比合并后多 {summary['overlap_minutes']:.0f} 分钟"
                     "（导出窗口互相重叠所致；消息级去重后正文不重复）。")
    else:
        lines.append("- 暂无可解析时间范围的文件。")
    lines += ["", f"- 消息键库：{key_count} 个唯一消息键；附件库：{media_count} 个唯一附件（按内容哈希）。",
              "", "## 文件清单", "",
              "| 文件名 | 覆盖起 | 覆盖止 | 新增消息 | 跳过重复 | 来源 zip | zip哈希前缀 | 内容哈希前缀 | 状态 |",
              "|---|---|---|---|---|---|---|---|---|"]
    for name in sorted(files):
        entry = files[name]
        status = entry.get("status", "")
        if entry.get("year_inferred"):
            status += "｜年份经推断"
        lines.append(
            f"| {name} | {entry.get('min') or '—'} | {entry.get('max') or '—'} "
            f"| {entry.get('new', 0)} | {entry.get('dup', 0)} | {entry.get('zip_name', '')} "
            f"| {entry.get('zip_sha', '')} | {(entry.get('sha256') or '')[:12]} | {status} |"
        )
    lines += ["", "## 最近入档记录（含幂等跳过）", "",
              "| 时间(UTC) | zip | 哈希前缀 | 结果 | 新增 | 重复 | 附件新/重 |",
              "|---|---|---|---|---|---|---|"]
    for record in records[-15:][::-1]:
        att = record.get("attachments", {})
        lines.append(
            f"| {record.get('at', '')[:19]} | {record.get('zip_name', '')} "
            f"| {(record.get('zip_sha256') or '')[:12]} | {record.get('result', '')} "
            f"| {record.get('new_messages', 0)} | {record.get('duplicate_messages', 0)} "
            f"| {att.get('new', 0)}/{att.get('dup', 0)} |"
        )
    lines += ["", "## 规则速览", "",
              "- 文件名取**本次新增消息**的最早~最晚时间（本地时间，24小时制 HHMM）；扩展名保留。",
              "- 消息键=（发送者/聊天标识, 时间戳[源里最细精度], 规范化内容）＋同导出内出现序号；",
              "  同内容不同时间**不是**重复；全重复导出不写文件（all duplicate）。",
              "- 同 zip（SHA-256）再次入档：已存在，跳过。附件按内容哈希只复制新的。",
              "- 解析不出时间结构的文件：整文件哈希去重，保留原名并标「时间未解析」。",
              ""]
    (archive_dir / "_存档索引.md").write_text("\n".join(lines), encoding="utf-8")
    return {
        "files": len(files), "merged_intervals": len(summary["merged"]),
        "gaps": len(summary["gaps"]), "overlap_minutes": summary["overlap_minutes"],
        "span": [_fmt(summary["span"][0]), _fmt(summary["span"][1])] if summary["span"] else None,
        "index": str(archive_dir / "_存档索引.md"),
    }


# ---- 补录 ----

def _zip_sort_key(path: Path) -> tuple:
    match = ZIP_NAME_DATE_RE.search(path.name)
    stamp = None
    if match:
        time_match = re.search(r"20\d{2}\d{2}\d{2}[_-]?(\d{2})(\d{2})(\d{2})", path.name)
        try:
            base = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
            if time_match:
                stamp = datetime(base.year, base.month, base.day,
                                 int(time_match.group(1)), int(time_match.group(2)), int(time_match.group(3)))
            else:
                stamp = datetime(base.year, base.month, base.day)
        except ValueError:
            stamp = None
    if stamp is None:
        stamp = datetime.fromtimestamp(path.stat().st_mtime)
    return (stamp, path.name)


def backfill(zips: list[Path], archive_dir: Path, report_md: Path | None = None) -> dict:
    """按时间顺序（zip 文件名时间/mtime 升序）补录，消息级去重；报告只写计数/文件名/时间范围/哈希前缀。"""
    started = time.monotonic()
    ordered = sorted(zips, key=_zip_sort_key)
    results = []
    for path in ordered:
        record = ingest_zip(Path(path), archive_dir)
        results.append(record)
    total_new = sum(r.get("new_messages", 0) for r in results)
    total_dup = sum(r.get("duplicate_messages", 0) for r in results)
    unparsed = sum(1 for r in results for f in r.get("files", []) if f.get("status") == "时间未解析")
    skipped = sum(1 for r in results if r.get("result") == "已存在，跳过")
    all_dup = sum(1 for r in results if r.get("result") == "all duplicate")
    index_summary = rebuild_index(archive_dir)
    elapsed = round(time.monotonic() - started, 2)
    summary = {
        "ok": True, "archive_dir": str(archive_dir), "zip_count": len(ordered),
        "archived": sum(1 for r in results if r.get("result") == "archived"),
        "skipped_existing": skipped, "all_duplicate": all_dup,
        "unparsed_files": unparsed,
        "new_messages": total_new, "duplicate_messages": total_dup,
        "attachments_new": sum(r.get("attachments", {}).get("new", 0) for r in results),
        "attachments_dup": sum(r.get("attachments", {}).get("dup", 0) for r in results),
        "coverage": index_summary, "elapsed_seconds": elapsed,
        "per_zip": [
            {"zip": r.get("zip_name"), "sha_prefix": (r.get("zip_sha256") or "")[:12],
             "result": r.get("result"), "new": r.get("new_messages", 0),
             "dup": r.get("duplicate_messages", 0),
             "total": sum(f.get("total", 0) for f in r.get("files", [])),
             "files": [{"name": f.get("name"), "status": f.get("status"),
                        "min": f.get("min"), "max": f.get("max"),
                        "new": f.get("new", 0), "dup": f.get("dup", 0)}
                       for f in r.get("files", [])],
             "elapsed_seconds": r.get("elapsed_seconds")}
            for r in results
        ],
    }
    if report_md is not None:
        report_md = Path(report_md)
        report_md.parent.mkdir(parents=True, exist_ok=True)
        lines = [
            "# 补录报告（Inbox\\Ready 现有 zip → 落盘存档）",
            "",
            f"> 生成：{datetime.now().astimezone().strftime('%Y-%m-%d %H:%M:%S')}（本地）。"
            "源目录只读（仅复制）；本报告只含计数、文件名、时间范围、哈希前缀，不含聊天正文。",
            "",
            "## 汇总",
            "",
            f"- zip 数：{summary['zip_count']}（按文件名时间升序处理）",
            f"- 入档 archived：{summary['archived']}；已存在跳过：{summary['skipped_existing']}；"
            f"全重复 all duplicate：{summary['all_duplicate']}；时间未解析文件：{summary['unparsed_files']}",
            f"- 消息：新增 {summary['new_messages']}；重复跳过 {summary['duplicate_messages']}",
            f"- 附件：新复制 {summary['attachments_new']}；哈希重复跳过 {summary['attachments_dup']}",
            f"- 耗时：{summary['elapsed_seconds']} 秒",
        ]
        cov = summary["coverage"]
        if cov.get("span"):
            lines.append(f"- 合并后总覆盖：{cov['span'][0]} ~ {cov['span'][1]}"
                         f"（{cov['merged_intervals']} 段；gap {cov['gaps']} 段；"
                         f"overlap {cov['overlap_minutes']:.0f} 分钟）")
        lines += ["", "## 每个 zip", "",
                  "| zip | 哈希前缀 | 结果 | 总消息 | 新增 | 重复 | 耗时(s) |",
                  "|---|---|---|---|---|---|---|"]
        for entry in summary["per_zip"]:
            lines.append(f"| {entry['zip']} | {entry['sha_prefix']} | {entry['result']} "
                         f"| {entry['total']} | {entry['new']} | {entry['dup']} "
                         f"| {entry['elapsed_seconds']} |")
        lines += ["", "## 产出文件（新增消息范围命名）", "",
                  "| 文件 | 覆盖起 | 覆盖止 | 新增 | 跳过 | 状态 |",
                  "|---|---|---|---|---|---|"]
        for entry in summary["per_zip"]:
            for f in entry["files"]:
                if f.get("name"):
                    lines.append(f"| {f['name']} | {f.get('min') or '—'} | {f.get('max') or '—'} "
                                 f"| {f.get('new', 0)} | {f.get('dup', 0)} | {f.get('status')} |")
        lines += ["", f"存档目录：`{summary['archive_dir']}`（仓库外）。索引：`_存档索引.md`。", ""]
        report_md.write_text("\n".join(lines), encoding="utf-8")
        summary["report"] = str(report_md)
    return summary