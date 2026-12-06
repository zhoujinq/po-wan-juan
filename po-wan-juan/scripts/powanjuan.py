#!/usr/bin/env python3
"""破万卷 v1.3.0：无第三方依赖的本地初始化、归档、去重、每日流水线、自检、执行卡与输出校验工具。"""

from __future__ import annotations

import argparse
import glob
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None

VERSION = "1.3.1"
SCHEMA_VERSION = 1
DAILY_LIMIT = 400
SKILL_DIR = Path(__file__).resolve().parents[1]
DEFAULT_BUDGET_SECONDS = 1800
DEFAULT_ITEM_TIMEOUT = 90

# v1.2.0：每日执行卡。模板是单一信源的「给 Agent 的完整提示词」，占位符运行时填入。
RUN_CARD_TEMPLATE = SKILL_DIR / "references" / "daily-run-prompt.md"
PLACEHOLDER_SKILL_DIR = "<SKILL目录>"
PLACEHOLDER_DATA_ROOT = "<数据目录>"
PLACEHOLDER_ZIP = "<请附上今天的微信聊天导出 zip>"
WECHAT_ZIP_GLOB = "WeChatBridge/Inbox/Ready/*/files/聊天记录_{stamp}*.zip"


def find_today_wechat_zip(day: date, environ: dict | None = None) -> Path | None:
    """在本机 WeChatBridge 收件箱里找当天最新的导出 zip；找不到就返回 None。"""
    env = os.environ if environ is None else environ
    stamp = day.strftime("%Y%m%d")
    bases = []
    local = env.get("LOCALAPPDATA") or env.get("XDG_DATA_HOME")
    if local:
        bases.append(Path(local))
    home = env.get("USERPROFILE") or env.get("HOME")
    if home:
        bases.append(Path(home) / "AppData" / "Local")
    seen: set[Path] = set()
    hits: list[Path] = []
    for base in bases:
        try:
            resolved = base.resolve()
        except OSError:
            resolved = base
        if resolved in seen:
            continue
        seen.add(resolved)
        pattern = str(resolved / WECHAT_ZIP_GLOB.format(stamp=stamp))
        hits.extend(Path(p) for p in glob.glob(pattern))
    files = [path for path in hits if path.is_file()]
    if not files:
        return None
    files.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    return files[0]


def load_run_card_template(skill_dir: Path | None = None) -> str:
    directory = Path(skill_dir) if skill_dir is not None else SKILL_DIR
    path = directory / "references" / "daily-run-prompt.md"
    if not path.is_file():
        path = RUN_CARD_TEMPLATE
    if not path.is_file():
        raise FileNotFoundError(f"找不到每日执行卡模板：{path}")
    return path.read_text(encoding="utf-8")


def render_daily_run_card(
    skill_dir: str | Path | None = None,
    data_root: str | Path | None = None,
    day: date | str | None = None,
    zip_path: str | Path | None = None,
    auto_zip: bool = False,
    environ: dict | None = None,
) -> str:
    """用模板生成完整执行卡。未提供的路径保留占位符，不编造本机目录。"""
    def _as_card_path(value: str | Path | None, placeholder: str) -> str:
        # 保留调用方给的斜杠形态，不强行 Path()，避免 Windows 把 /tmp/x 变成 \tmp\x。
        if not value:
            return placeholder
        return os.path.expanduser(str(value).strip())

    filled_skill = _as_card_path(skill_dir, PLACEHOLDER_SKILL_DIR)
    filled_root = _as_card_path(data_root, PLACEHOLDER_DATA_ROOT)
    if isinstance(day, date):
        filled_day = day.isoformat()
        day_obj = day
    elif day:
        filled_day = str(day)
        day_obj = date.fromisoformat(str(day))
    else:
        root_for_tz = Path(data_root) if data_root else None
        day_obj = parse_day(None, root_for_tz)
        filled_day = day_obj.isoformat()
    filled_zip = PLACEHOLDER_ZIP
    if zip_path:
        filled_zip = os.path.expanduser(str(zip_path).strip().strip('"').strip("'"))
    elif auto_zip:
        found = find_today_wechat_zip(day_obj, environ=environ)
        if found is not None:
            filled_zip = str(found)
    template = load_run_card_template(Path(skill_dir) if skill_dir else SKILL_DIR)
    text = (
        template.replace("{{SKILL_DIR}}", filled_skill)
        .replace("{{DATA_ROOT}}", filled_root)
        .replace("{{DATE}}", filled_day)
        .replace("{{ZIP_PATH}}", filled_zip)
        .replace("\r\n", "\n")
    )

    filled_values = [value for value in (filled_skill, filled_root, filled_zip)
                     if value and not value.startswith("<")]
    if filled_values and all("/" in value and "\\" not in value for value in filled_values):
        text = text.replace("\\", "/")
    return text.strip() + "\n"


def command_print_daily_prompt(args: argparse.Namespace) -> int:
    """打印给 Agent 的完整每日执行卡（纯文本）。不创建目录、不弹窗。"""
    skill = os.path.expanduser(args.skill_dir) if getattr(args, "skill_dir", None) else SKILL_DIR
    root = os.path.expanduser(args.root) if getattr(args, "root", None) else None
    day = parse_day(getattr(args, "date", None), root)
    zip_path = getattr(args, "zip", None)
    auto_zip = bool(getattr(args, "auto_zip", False)) and not zip_path
    text = render_daily_run_card(
        skill_dir=skill,
        data_root=root,
        day=day,
        zip_path=zip_path,
        auto_zip=auto_zip,
    )
    if getattr(args, "as_json", False):
        emit({
            "ok": True,
            "version": VERSION,
            "date": day.isoformat(),
            "skill_dir": str(skill),
            "data_root": str(root) if root else None,
            "zip_path": zip_path or (find_today_wechat_zip(day) if auto_zip else None),
            "text": text,
        })
    else:
        # 给用户/Agent 直接复制，不加 JSON 包裹。
        sys.stdout.write(text if text.endswith("\n") else text + "\n")
    return 0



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
                "archive_dir": None,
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
        "profile/coach-profile.json": coach_profile_template_json(),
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
        "next": ("数据目录已就绪（存放目录由使用者选定）。本地画像模板在 profile/coach-profile.json"
                 "（空白，填写后只留本机、绝不进公开仓库）；经用户确认后执行 confirm-profile；启动每日循环用 start-daily。"),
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
    r"|\d{4}-\d{2}-\d{2}(?:\s+\d{1,2}:\d{2})?|星期[一二三四五六日天](?:\s*\d{1,2}:\d{2})?"
    r"|\d{4}年\d{1,2}月\d{1,2}日\s+\d{1,2}:\d{2}(?::\d{2})?"
    r"|\d{4}/\d{1,2}/\d{1,2}\s+\d{1,2}:\d{2}(?::\d{2})?"
    r"|\d{1,2}月\d{1,2}日\s*\d{1,2}:\d{2}(?::\d{2})?"
    r"|\d{1,2}:\d{2})$"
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
    lines = text.splitlines()
    # 真实微信导出 txt 为「发送者行＋时间行＋体」块：时间行前紧邻的独立行是发送者
    # 元信息（前一行空/文件头），不进消息正文，避免污染随笔与去重键。
    sender_indices: set[int] = set()
    for index, line in enumerate(lines):
        stripped = line.strip()
        if not REL_TIME_RE.match(stripped) or MSG_HEADER_RE.match(stripped):
            continue
        if index > 0 and lines[index - 1].strip() and (index - 2 < 0 or not lines[index - 2].strip()):
            prev = lines[index - 1].strip()
            if (not REL_TIME_RE.match(prev) and not MSG_HEADER_RE.match(prev)
                    and not URL_RE.fullmatch(prev) and not prev.startswith(("#", ">"))):
                sender_indices.add(index - 1)
    messages: list[dict] = []
    current: dict | None = None
    for index, line in enumerate(lines):
        if index in sender_indices:
            continue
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
            # 第5轮 t53u：整行裸 URL 沿用所在消息块的时间（真实导出里 URL 常独占一行，
            # 属于上方时间行的消息）；无上下文时仍为 None。daily-summary 按时间范围计数依赖此值。
            carried_time = current.get("time") if current else None
            current = {"time": carried_time, "lines": [stripped]}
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
    """归档每日投喂 zip：先落盘存档（消息级去重），再安全解压、以存档新消息文件拆条。

    第3轮 t44u/t46u：--zip 接受用户直接粘贴的路径（带/不带引号、含中文空格）；
    存档默认在仓库外的落盘存档目录（config.archive_dir 可改，""=禁用）；
    源路径只读。存档后的新消息文件作为拆条与 run-daily 的输入。
    """
    root = root_path(args.root)
    if not (root / "config.json").exists():
        raise FileNotFoundError("数据目录尚未初始化，请先执行 init。")
    ca = load_sibling("chat_archive")
    zip_path = ca.clean_input_path(args.zip)
    ca.validate_zip_path(zip_path)
    day = parse_day(args.date, root)
    config = load_config(root)
    archive_dir = resolve_archive_dir(config, args, ca)
    data = zip_path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()

    archive_result = None
    if archive_dir is not None:
        archive_result = ca.ingest_zip(zip_path, archive_dir, fallback_day=day)

    log_file = root / "state" / "ingest-log.jsonl"
    if any(entry.get("kind") == "zip" and entry.get("sha256") == digest for entry in read_jsonl(log_file)):
        emit({"ok": True, "duplicate": True, "sha256": digest,
              "message": "相同 zip 已归档，本次跳过。",
              "archive": archive_summary(archive_result)})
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
    arch_by_member = {f["member"]: f for f in (archive_result or {}).get("files", [])}
    text_paths = sorted(
        path for path in extract_dir.rglob("*")
        if path.is_file() and path.suffix.lower() in TEXT_SUFFIXES
    )
    for path in text_paths:
        rel = path.relative_to(extract_dir).as_posix()
        entry = arch_by_member.get(rel)
        if entry and entry.get("status") == "all duplicate":
            continue  # 全部消息已存档：不重复拆条
        if entry and entry.get("archived_path"):
            # 以存档后的（仅新消息）文件为输入
            raw = Path(entry["archived_path"]).read_text(encoding="utf-8-sig")
            origin = entry["archived_path"]
        else:
            raw = path.read_text(encoding="utf-8-sig")
            origin = str(path)
        text_files.append(rel)
        append_raw_record(root, day, raw, origin=origin)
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
        "archive": archive_summary(archive_result),
    }
    with log_file.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(event, ensure_ascii=False) + "\n")
    emit({"ok": True, "duplicate": False, **event})
    return 0


def resolve_archive_dir(config: dict, args: argparse.Namespace, ca) -> Path | None:
    """存档目录解析：CLI 覆盖 > config.archive_dir > 每用户默认文件；""/false=禁用。

    产品默认路径不写死在仓库（隐私边界）；本机默认记录在
    %LOCALAPPDATA%\\PoWanJuan\\archive-dir.txt（仓库外）。都未设置→本次不落盘存档。
    """
    override = getattr(args, "archive_dir", None)
    if override:
        return Path(override).expanduser().resolve()
    if getattr(args, "no_archive", False):
        return None
    value = config.get("archive_dir", None)
    if value == "" or value is False:
        return None
    if value:
        return Path(str(value)).expanduser().resolve()
    return ca.default_archive_dir()


def archive_summary(archive_result: dict | None) -> dict | None:
    """入档结果摘要：只含计数、文件名、时间范围、哈希前缀，不含聊天正文。"""
    if not archive_result:
        return None
    return {
        "result": archive_result.get("result"),
        "new_messages": archive_result.get("new_messages", 0),
        "duplicate_messages": archive_result.get("duplicate_messages", 0),
        "files": [
            {"name": f.get("name"), "status": f.get("status"),
             "min": f.get("min"), "max": f.get("max"),
             "new": f.get("new", 0), "dup": f.get("dup", 0)}
            for f in archive_result.get("files", [])
        ],
        "attachments": archive_result.get("attachments", {}),
        "zip_sha_prefix": (archive_result.get("zip_sha256") or "")[:12],
    }


def command_archive_zip(args: argparse.Namespace) -> int:
    """只把单个聊天 zip 落盘存档（消息级去重），不需要数据目录。源只读。"""
    ca = load_sibling("chat_archive")
    zip_path = ca.clean_input_path(args.zip)
    ca.validate_zip_path(zip_path)
    archive_dir = ca.require_archive_dir(args.archive_dir)
    day = date.fromisoformat(args.date) if args.date else None
    record = ca.ingest_zip(zip_path, archive_dir, fallback_day=day)
    emit({"ok": True, "archive_dir": str(archive_dir), **archive_summary(record),
          "index": str(archive_dir / "_存档索引.md")})
    return 0


def command_archive_backfill(args: argparse.Namespace) -> int:
    """按时间顺序批量补录 zip（消息级去重）；报告只写计数/文件名/时间范围/哈希前缀。"""
    ca = load_sibling("chat_archive")
    source = Path(args.source).expanduser().resolve()
    if not source.is_dir():
        raise FileNotFoundError(f"补录来源目录不存在：{source}")
    zips = [p for p in source.glob(args.pattern) if p.is_file() and p.suffix.lower() == ".zip"]
    if not zips:
        raise ValueError(f"来源目录下没有匹配 {args.pattern} 的 zip：{source}")
    archive_dir = ca.require_archive_dir(args.archive_dir)
    report = Path(args.report).expanduser().resolve() if args.report else None
    summary = ca.backfill(zips, archive_dir, report_md=report)
    emit(summary)
    return 0


def command_archive_index(args: argparse.Namespace) -> int:
    """重建存档索引（修复/查看用）。"""
    ca = load_sibling("chat_archive")
    archive_dir = ca.require_archive_dir(args.archive_dir)
    if not archive_dir.is_dir():
        raise FileNotFoundError(f"存档目录不存在：{archive_dir}")
    emit({"ok": True, **ca.rebuild_index(archive_dir)})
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
    info = week_info(parse_day(args.date, root), root)
    # 第6轮：周报同「个人认知教练」定位；writing_brief 只含规则要点与画像路径，不含画像内容。
    info["writing_brief"] = writing_brief(root, "week")
    emit(info)
    return 0


# ---- 第5轮 t53u：日报新格式（正文≤400放最前，非正文信息在分隔线之后） ----
# ---- 第6轮 t55u：个人认知教练定位——正文＝判断与长进，不是新闻摘要 ----

DAILY_SUMMARY_HEADING_RE = re.compile(r"^##\s*今日摘要\s*$")
DAILY_SEPARATOR_RE = re.compile(r"^---\s*$")
NON_BODY_HEADING = "## 以下为非正文信息（今日材料 / 统计 / 降级 / 来源 / 路径）"

# 本地画像配置：只放使用者选定的数据目录，空白模板由 init/migrate-config 补建，
# 已存在绝不覆盖；真实填写内容绝不进公开仓库（仓库只允许虚构示例）。
COACH_PROFILE_RELATIVE = Path("profile") / "coach-profile.json"
COACH_PROFILE_FIELDS = (
    "schema_version", "role_context", "focus_areas", "priorities", "tone", "avoid", "notes",
)
COACH_PROFILE_TEMPLATE = {
    "schema_version": 1,
    "role_context": "",
    "focus_areas": [],
    "priorities": [],
    "tone": "",
    "avoid": [],
    "notes": "",
}


def coach_profile_template_json() -> str:
    return json.dumps(COACH_PROFILE_TEMPLATE, ensure_ascii=False, indent=2) + "\n"


DAILY_PLACEHOLDER_MARK = "【待撰写】"
DAILY_PLACEHOLDER_BODY = (
    "【待撰写】请按“个人认知教练”写法（先判断→与你的关系→最多一个小动作；"
    "先读 profile/coach-profile.json）撰写本段，≤400字；材料见下方“今日材料”。"
)

# 新格式正文禁用语句：命中即不合格（exit 2）。violations 只给规则名/提示/字符序号，
# 绝不回显匹配到的原文。旧格式（无「## 今日摘要」）不查禁用语句；非正文部分不检查。
FORBIDDEN_BODY_RULES = (
    ("title_marks", re.compile(r"[《》]"),
     "正文不得出现文章/视频标题（书名号）；标题清单与一句话要点放分隔线后的「今日材料」小节。"),
    ("count_phrase", re.compile(r"共\s*(?:有\s*)?[0-9一二三四五六七八九十百两]+\s*(?:条|篇|个)|今日共|新记录"),
     "正文不堆数量统计（共N条/篇/个、今日共、新记录式计数）；数量统计放分隔线之后的非正文小节。"),
    ("suggest_read", re.compile(r"建议(?:只|先)?(?:精读|细读|略读|二选一|必读)|二选一"),
     "正文不做新闻摘要式筛选指令（精读/略读/二选一类措辞）；给判断与长进，读哪篇的取舍放「今日材料」。"),
    ("skippable", re.compile(r"可(?:以)?略过|无需处理|可(?:以)?跳过"),
     "正文不写「可略过/无需处理」式交代；没价值的内容直接不提。"),
    ("placeholder", re.compile(re.escape(DAILY_PLACEHOLDER_MARK)),
     "正文仍是无人值守占位草稿：须由 Agent 先读本地画像，按「个人认知教练」写法撰写并通过校验后才能交付。"),
)


# ---- v1.1.0：「个人认知教练」硬性验收（--strict / finish-daily 默认开启） ----
# 把 12-03 被验收的写法冻结成可机检的规则：任何 Agent 写出的正文都要过同一道门。
# 只给规则名/提示/字符序号，绝不回显原文。旧格式（无「## 今日摘要」）一律判不合格。
STRICT_MIN_BODY = 150
ACTION_MARK_RE = re.compile(r"小动作|值得想的问题")
LEAD_TAKEAWAY_RE = re.compile(r"带走|判断|想明白|最值得|最要紧|一句话")
STRICT_BODY_RULES = (
    ("bullet_digest", re.compile(r"(?m)^\s*(?:[-*•·]\s|\d+\s*[.、)）]|[①②③④⑤⑥⑦⑧⑨⑩]|\[\d{8}-\d{3}\])"),
     "正文不能是条目清单/新闻流水账：写成连贯的人话段落；条目清单放「今日材料」。"),
    ("heading_in_body", re.compile(r"(?m)^\s*#"),
     "正文里不能再出现小标题；正文是一段（或几段）连贯的话。"),
    ("url_in_body", re.compile(r"https?://|www\.", re.IGNORECASE),
     "正文不放链接；来源链接放分隔线之后的「来源链接」小节。"),
    ("path_in_body", re.compile(r"[A-Za-z]:\\|(?:^|[\s(（])/(?:home|Users|daily|memory|archive)/"),
     "正文不放本地路径；路径放分隔线之后的「存档与路径」小节。"),
    ("digest_phrase", re.compile(r"今日要闻|今日速览|新闻摘要|要闻速递|本期|盘点|一句话要点|要点如下|以下是|今天读了|今天转了|今天收藏了"),
     "这是新闻摘要/流水账口吻：破万卷是个人认知教练，正文写判断与长进，不复述读了什么。"),
)


def strict_body_violations(body: str, fmt: str, rest: str) -> list[dict]:
    """v1.1.0 硬性验收：个人认知教练标准（先判断→落到他自己的决定→连到长期成长→一个小动作）。"""
    if fmt != "new":
        return [{"rule": "legacy_format", "position": 0,
                 "hint": "必须用新格式：# 破万卷日报 <日期> → ## 今日摘要 → 正文 → --- → 今日材料等非正文。"}]
    out: list[dict] = []
    compact = re.sub(r"\s+", "", body)
    if 0 < len(compact) < STRICT_MIN_BODY:
        out.append({"rule": "too_short", "position": 0,
                    "hint": f"正文少于 {STRICT_MIN_BODY} 字：一两句话撑不起「判断→与你的关系→长期成长→小动作」，请写满 250–400 字。"})
    for rule, pattern, hint in STRICT_BODY_RULES:
        match = pattern.search(body)
        if match:
            out.append({"rule": rule, "hint": hint, "position": match.start()})
    lead = compact[:90]
    if compact and not LEAD_TAKEAWAY_RE.search(lead):
        out.append({"rule": "lead_takeaway", "position": 0,
                    "hint": "开头 90 字内要先亮出今天最值得带走的判断（优先用他自己转给自己的那句话）。"})
    if body.count("你") < 3:
        out.append({"rule": "user_anchor", "position": 0,
                    "hint": "正文要落到「你」身上：这个判断怎样落进你今天的决定、和你的长期成长有什么关系（至少 3 处「你」）。"})
    actions = ACTION_MARK_RE.findall(body)
    if not actions:
        out.append({"rule": "missing_action", "position": 0,
                    "hint": "结尾要有且只有一个具体小动作，写成「小动作：……」（或「值得想的问题：……」）。"})
    elif len(actions) > 1:
        out.append({"rule": "too_many_actions", "position": body.find(actions[1]),
                    "hint": "只留一个小动作（或一个值得想的问题），多了就成了待办清单。"})
    if not re.search(r"(?m)^\s*(?:\*\*|#+\s*)?今日材料", rest):
        out.append({"rule": "missing_materials", "position": 0,
                    "hint": "分隔线 --- 之后必须有「今日材料」小节（标题清单与一句话要点），以及统计/降级/来源/路径。"})
    return out


def writing_brief(root: Path | None = None, kind: str = "daily") -> dict:
    """写法规则要点＋本地画像文件路径。不读取、不包含任何画像内容。"""
    profile_path = str(root / COACH_PROFILE_RELATIVE) if root else COACH_PROFILE_RELATIVE.as_posix()
    brief = {
        "positioning": "个人认知教练，不是新闻摘要：产出是判断与长进，不是内容复述。",
        "profile_file": profile_path,
        "profile_policy": ("撰写前先读该本地画像文件；缺失或空白时按通用定位写并提示用户补全；"
                           "画像内容绝不进入本 JSON、对话复述或公开仓库。"),
        "forbidden": [
            "正文出现文章/视频标题（书名号）",
            "共N条/篇/个、今日共、新记录式计数",
            "建议精读/建议只精读/二选一式筛选指令",
            "可略过/无需处理",
            "【待撰写】占位未定稿",
            "大段复制粘贴原文引用",
        ],
        "non_body": ("标题清单、数量统计、降级说明、来源链接、路径一律放第一条 --- 之后的非正文小节"
                     "（今日材料 / 统计 / 降级 / 来源 / 路径）。"),
        "standard_file": str(SKILL_DIR / "references" / "coach-writing-standard.md"),
        "gold_examples": [str(p) for p in sorted((SKILL_DIR / "references" / "gold").glob("gold-*.md"))],
        "finish_command": ("python scripts/powanjuan.py finish-daily --root <数据目录> --date <YYYY-MM-DD> "
                           "[--agent-seconds N]：硬性验收（--strict）通过才弹结果窗；不通过按 violations 改写后重跑。"),
    }
    if kind == "week":
        brief["rules"] = [
            "约1000字（目标900–1100），写这一周认知上的变化：修正或加深了哪个常见认知",
            "讲清与用户自己的关系：工作、做 Agent 产品与工具、投资、生活状态",
            "给一两个值得持续追的问题，不提前替用户回答",
            "一篇亲读推荐：说明为什么对用户此刻重要，不是内容摘要；没有合格者宁缺毋滥",
            "不堆标题、不堆数字；写人话，有真知灼见",
        ]
    else:
        brief["rules"] = [
            "①先给一两句今天最值得带走的判断",
            "②再讲这个判断与用户自己的关系：对工作、做 Agent 产品与工具、投资、生活状态意味着什么，修正或加深了哪个常见认知",
            "③最多一个马上能做的小动作或值得想的问题",
            "④不列文章标题、不堆数字（只可保留一个支撑结论的关键数字），没价值的内容直接不提",
            "⑤用户转给自己的随笔、情绪图也是信号，反映最近在想什么，可以点到、不说教",
            "⑥写人话，有真知灼见；正文≤400字（含标点）",
        ]
    return brief


def daily_body_status(root: Path, day: date) -> str:
    """日报正文状态：placeholder（缺失/空白/含占位标记）或 final（已撰写）。"""
    path = root / "daily" / f"{day.isoformat()}.md"
    if not path.is_file():
        return "placeholder"
    try:
        body, _fmt = split_daily_body(path.read_text(encoding="utf-8-sig"))
    except OSError:
        return "placeholder"
    if not body.strip() or DAILY_PLACEHOLDER_MARK in body:
        return "placeholder"
    return "final"


def split_daily_body(text: str) -> tuple[str, str]:
    """返回（计入字数的正文, 格式标记）。

    新格式：含「## 今日摘要」标题 → 正文＝该标题与之后第一条独立 `---` 之间的内容
    （不含标题本身；无分隔线时到文件末尾）。统计/降级/来源/路径等非正文不计字数。
    旧格式（无该标题）：兼容旧规则＝第一个独立 `---` 前的全部内容（含标题）。
    """
    lines = text.splitlines()
    heading_idx = None
    for index, line in enumerate(lines):
        if DAILY_SUMMARY_HEADING_RE.match(line.strip()):
            heading_idx = index
            break
    if heading_idx is None:
        return re.split(r"\r?\n---\r?\n", text, maxsplit=1)[0], "legacy"
    end = len(lines)
    for index in range(heading_idx + 1, len(lines)):
        if DAILY_SEPARATOR_RE.match(lines[index].strip()):
            end = index
            break
    return "\n".join(lines[heading_idx + 1:end]), "new"


def daily_rest(text: str) -> str:
    """第一条独立 --- 之后的非正文部分（今日材料/统计/降级/来源/路径）。"""
    parts = re.split(r"(?m)^\s*---\s*$", text, maxsplit=1)
    return parts[1] if len(parts) > 1 else ""


def command_validate_daily(args: argparse.Namespace) -> int:
    path = Path(args.file).expanduser().resolve()
    text = path.read_text(encoding="utf-8-sig")
    body, fmt = split_daily_body(text)
    count = len(re.sub(r"\s+", "", body))
    too_long = count > args.limit
    empty = fmt == "new" and count == 0
    violations: list[dict] = []
    if fmt == "new":
        # 第6轮：新格式正文查禁用语句；只报规则名/提示/字符序号，不回显匹配原文。
        for rule, pattern, hint in FORBIDDEN_BODY_RULES:
            match = pattern.search(body)
            if match:
                violations.append({"rule": rule, "hint": hint, "position": match.start()})
    strict = bool(getattr(args, "strict", False))
    if strict:
        violations.extend(strict_body_violations(body, fmt, daily_rest(text)))
    ok = not (too_long or empty or violations)
    result = {
        "ok": ok,
        "file": str(path),
        "format": fmt,
        "count_non_whitespace": count,
        "limit": args.limit,
        "remaining": args.limit - count,
        "violations": violations,
        "strict": strict,
        "rule": ("新格式：「## 今日摘要」与之后第一条 --- 之间的正文非空白字符（含标点、不含标题）≤limit，"
                 "正文不可空白，且不得命中禁用语句（书名号标题/计数/建议精读类/可略过类/占位草稿）；"
                 "violations 只给规则名、提示与正文内字符序号（0起），不回显原文。"
                 "统计/降级/来源/路径/今日材料等非正文不计字数、不查禁用语句。"
                 "旧格式（无「## 今日摘要」）兼容旧规则：第一个独立 --- 前全部非空白字符（含标题），不查禁用语句。"),
    }
    if empty:
        result["error"] = ("「## 今日摘要」正文为空：请按「个人认知教练」写法给出判断与长进（≤400字），"
                           "非正文信息放分隔线之后。")
    emit(result)
    return 0 if ok else 2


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
    extracts_dir = root / "memory" / "extracts" / day.isoformat()
    extracts_count = len(list(extracts_dir.glob("*.json"))) if extracts_dir.is_dir() else 0
    last_run = latest_run_state(root)
    failures = None
    failures_file = root / "state" / f"failures-{day.isoformat()}.json"
    if failures_file.exists():
        try:
            failures = json.loads(failures_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass
    emit({
        "ok": config_file.exists(),
        "version": VERSION,
        "root": str(root),
        "date": day.isoformat(),
        "profile_confirmed": bool(config.get("profile_confirmed", False)),
        "feed_format": config.get("feed_format", "text"),
        "daily_loop": daily_loop_state(config),
        "files": {name: {"path": str(path), "exists": path.exists()} for name, path in paths.items()},
        "extracts": {"dir": str(extracts_dir), "count": extracts_count},
        "last_run": last_run,
        "failures": failures,
        "week": week_info(day, root),
    })
    return 0 if config_file.exists() else 1


# ---- v1.0.0：每日流水线 run-daily / 自检 doctor / 配置迁移 ----

def load_sibling(name: str):
    """按文件位置加载同目录脚本模块（fetch_article / bili_cc），便于测试替换。"""
    path = Path(__file__).resolve().parent / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"pwj_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def call_captured(function, **kwargs) -> tuple[int, dict]:
    """在进程内调用另一命令并捕获其 JSON 输出（不污染本命令 stdout）。"""
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = function(argparse.Namespace(**kwargs))
    return code, json.loads(buffer.getvalue())


class RunLogger:
    """每次运行一份可读日志：步骤、每条结果、耗时与预算；绝不写 cookie。"""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.handle = path.open("a", encoding="utf-8", newline="\n")

    def log(self, message: str) -> None:
        stamp = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
        self.handle.write(f"[{stamp}] {message}\n")
        self.handle.flush()

    def close(self) -> None:
        self.handle.close()


def bili_settings(root: Path, config: dict) -> dict:
    bili = dict(config.get("bili") or {})
    bili.setdefault("profile_dir", str(root / "runtime" / "bili-edge-profile"))
    bili.setdefault("connect_port", 9222)  # 方案B默认：主 Edge 调试端口（第2轮 t43u 决定）
    bili.setdefault("prefer", "cc")
    return bili


def extract_path(root: Path, day: date, item_id: str) -> Path:
    return root / "memory" / "extracts" / day.isoformat() / f"{item_id}.json"


def write_extract(root: Path, day: date, item: dict, payload: dict) -> Path:
    path = extract_path(root, day, item["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "id": item["id"],
        "date": day.isoformat(),
        "type": item.get("type"),
        "carrier": item.get("carrier"),
        "title": item.get("title") or payload.get("title") or "",
        "source": item.get("url") or item.get("path") or "用户输入",
        "message_time": item.get("message_time"),
        "status": payload.get("status", "未读全文"),
        "tool": payload.get("tool", "powanjuan.py run-daily"),
        "text": payload.get("text", ""),
        "evidence": payload.get("evidence", []),
        "evidence_files": payload.get("evidence_files", []),
        "limits": payload.get("limits", ""),
        "extracted_at": datetime.now(timezone.utc).isoformat(),
    }
    for key in ("subtitle_level", "subtitle_lan", "subtitle_chars", "subtitle_source",
                "first_id", "error", "needs_action", "login_path"):
        if key in payload:
            record[key] = payload[key]
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def extract_one_item(root: Path, day: date, item: dict, config: dict,
                     item_timeout: float, fa, bc) -> dict:
    """单条轻量抽取。任何异常向上抛，由 run-daily 隔离并记失败清单。"""
    kind = item.get("type")
    evidence_dir = root / "archive" / day.isoformat() / "evidence" / item["id"]
    if kind == "note":
        return {
            "status": "用户原文", "tool": "run-daily（原样保留）",
            "text": item.get("text", ""),
            "evidence": [f"消息时间 {item.get('message_time') or '未知'}；来源 {item.get('source_file', '')}"],
            "limits": "",
        }
    if kind in ("image", "file"):
        rel = item.get("path", "")
        abs_path = root / "inbox" / day.isoformat() / "解压" / rel
        return {
            "status": "未读全文", "tool": "run-daily（登记附件）",
            "text": "",
            "evidence": [f"附件相对路径 {rel}"],
            "evidence_files": [str(abs_path)] if abs_path.exists() else [],
            "limits": "脚本无视觉/文件解析能力：待宿主 Agent 识图或按范围抽取；原件已归档。",
        }
    if kind == "link":
        url = item.get("url", "")
        carrier = item.get("carrier", "")
        if carrier == "B站视频":
            bili = bili_settings(root, config)
            profile = Path(bili["profile_dir"]) if bili.get("profile_dir") else None
            # 第3轮 A5：用户导出字幕（VCaption .md/.srt）作零登录兜底，
            # 降级链排在 CC/AI（需登录）之后、ASR 之前；config.bili.user_exports 按 BV 号映射路径。
            user_export = None
            exports = bili.get("user_exports") or {}
            bv_match = re.search(r"BV[0-9A-Za-z]{10}", url)
            if bv_match and bv_match.group(0) in exports:
                user_export = exports[bv_match.group(0)]
            result = bc.fetch_subtitle(
                url, evidence_dir, profile_dir=profile,
                connect_port=bili.get("connect_port"), prefer=bili.get("prefer", "cc"),
                timeout=item_timeout,
                user_export=user_export, user_export_priority=False,
            )
            level = result.get("level", "none")
            if not result.get("ok"):
                raise RuntimeError(f"B站取数失败：{result.get('error')}")
            text = ""
            if result.get("text_file"):
                text = Path(result["text_file"]).read_text(encoding="utf-8")
            status = {
                "cc": "全文已读（UP主CC字幕）",
                "ai": "全文已读（AI字幕）",
                "user-export": "全文已读（用户导出字幕）",
                "asr": "全文已读（本地转写）",
                "none": "未读声音/未读全文（无字幕）",
            }[level]
            needs = result.get("needs_action")
            limits = "" if level != "none" else "CC/AI/ASR 均不可得；未看画面。"
            if needs:
                # 可见降级：该条明确标注，降级链仍继续，绝不静默
                status += "｜需B站登录/需开启Edge调试端口"
                limits = (limits + " " if limits else "") + (
                    "需B站登录/需开启Edge调试端口：运行 po-wan-juan\\scripts\\edge-debug-helper.ps1"
                    "（需确认重启 Edge）或在主 Edge 登录 B站后，重跑 run-daily 可补 CC。"
                )
            return {
                "status": status, "tool": result.get("tool", "bili_cc.py"),
                "title": result.get("title") or item.get("title", ""),
                "text": text,
                "evidence": [f"BV={result.get('bvid')} cid={result.get('cid')}；字幕级别={level}；语言={result.get('lan')}"],
                "evidence_files": [p for p in (result.get("subtitle_file"), result.get("text_file")) if p],
                "limits": limits,
                "subtitle_level": level, "subtitle_lan": result.get("lan"),
                "subtitle_chars": result.get("chars", 0),
                "subtitle_source": result.get("subtitle_source"),
                "needs_action": needs, "login_path": result.get("login_path"),
            }
        if carrier == "视频号":
            return {
                "status": "无法访问", "tool": "run-daily（载体判定）",
                "text": "", "evidence": [url], "evidence_files": [],
                "limits": "视频号链接通常只能在微信内打开；请使用者提供录屏或视频文件。",
            }
        html = fa.fetch_html(url, timeout=int(item_timeout))
        parsed = fa.parse_article_html(html, url)
        evidence_dir.mkdir(parents=True, exist_ok=True)
        (evidence_dir / "raw.html").write_text(html, encoding="utf-8")
        (evidence_dir / "text.txt").write_text(parsed["title"] + "\n\n" + parsed["text"], encoding="utf-8")
        (evidence_dir / "images.json").write_text(json.dumps(parsed["images"], ensure_ascii=False, indent=2), encoding="utf-8")
        has_text = bool(parsed["text"].strip())
        return {
            "status": "全文已读" if has_text else "仅摘要",
            "tool": "fetch_article.py（标准库）",
            "title": parsed["title"] or item.get("title", ""),
            "text": parsed["text"],
            "evidence": [f"正文 {len(parsed['text'])} 字；图 {len(parsed['images'])} 张；raw.html 已归档"],
            "evidence_files": [str(evidence_dir / "raw.html"), str(evidence_dir / "text.txt")],
            "limits": "" if has_text else "页面无可抽正文（可能登录墙/纯图帖）；未看画面。",
        }
    return {"status": "未读全文", "text": "", "limits": f"未知条目类型 {kind}"}


def auto_daily_draft(root: Path, day: date, extracts: list[dict], stats: dict,
                     paths: dict | None = None) -> str:
    """无人值守时的诚实日摘草稿（第6轮：正文＝占位，材料入非正文）。

    脚本不替 Agent 写判断：正文是一行【待撰写】占位（validate-daily 的 placeholder
    规则判为不合格，保证未定稿不会被当成最终日报）。标题清单与每条一句话要点放
    「今日材料」小节；统计/降级/来源/路径照旧。Agent 须先读 profile/coach-profile.json，
    按「个人认知教练」写法（先判断→与你的关系→最多一个小动作）撰写正文后交付。
    """

    def material_line(entry: dict) -> str:
        kind = entry.get("type")
        title = (entry.get("title") or ("用户随笔" if kind == "note" else "无标题")).strip()[:40]
        carrier = entry.get("carrier") or kind or "链接"
        status = str(entry.get("status") or "状态未知")
        text = str(entry.get("text") or "").strip()
        if text:
            point = re.split(r"(?<=[。！？!?])", text, maxsplit=1)[0].strip()[:60]
        else:
            point = "无机器可读文本（待识图/字幕/附件解析）"
        if point and point[-1] not in "。！？!?":
            point += "。"
        worth = "候选（全文已读，供撰写正文时取舍）" if status.startswith("全文已读") else f"暂不（{status}）"
        return f"- [{entry.get('id', '?')}] 《{title}》（{carrier}｜{status}）：{point}亲读：{worth}"

    materials = "\n".join(material_line(e) for e in extracts) or "- 今天没有条目。"
    sources = "\n".join(
        f"- [{e['id']}] 《{(e.get('title') or '无标题').strip()[:40]}》（{e.get('status', '')}）：{e.get('source', '')}"
        for e in extracts if str(e.get("status", "")).startswith("全文已读")
    ) or "- 今天没有完整抽取的条目。"
    degraded = "\n".join(
        f"- [{e['id']}] {e.get('needs_action')}：开启端口/登录后重跑 run-daily 可补全。"
        for e in extracts if e.get("needs_action")
    ) or "- 本次无降级。"
    paths = paths or {}
    daily_path = paths.get("daily", str(root / "daily" / f"{day.isoformat()}.md"))
    log_path = paths.get("log", str(root / "logs"))
    failures_path = paths.get("failures", str(root / "state" / f"failures-{day.isoformat()}.json"))
    extracts_dir = paths.get("extracts", str(root / "memory" / "extracts" / day.isoformat()))
    evidence_dir = paths.get("evidence", str(root / "archive" / day.isoformat()))
    return (
        f"# 破万卷日报 {day.isoformat()}\n\n## 今日摘要\n\n{DAILY_PLACEHOLDER_BODY}\n\n---\n\n"
        f"{NON_BODY_HEADING}\n\n"
        "**今日材料（标题清单与一句话要点；正文不引用标题）**\n" + materials + "\n\n"
        "**统计（仅本次投喂）**\n"
        f"- 收到 {stats['total']} 条；唯一 {stats['unique']} 条；重复跳过 {stats['duplicate']} 条\n"
        f"- 完整抽取 {stats['read']} 条；失败 {stats['failed']} 条\n"
        f"- 脚本处理耗时 {stats['elapsed']} 秒\n\n"
        "**降级说明**\n" + degraded + "\n\n"
        "**来源链接**\n" + sources + "\n\n"
        "**存档与路径**\n"
        f"- 日报：{daily_path}\n"
        f"- 日志：{log_path}\n"
        f"- 失败清单：{failures_path}\n"
        f"- 抽取：{extracts_dir}\n"
        f"- 证据：{evidence_dir}\n"
        "- 本草稿由 run-daily 自动生成：正文为占位（draft_is_placeholder=true），须由 Agent 先读 "
        "profile/coach-profile.json，按「个人认知教练」写法撰写正文并通过 validate-daily 后交付；不覆盖已存在的日报。\n"
    )


def command_run_daily(args: argparse.Namespace) -> int:
    root = root_path(args.root)
    config = load_config(root)
    day = parse_day(args.date, root)
    budget = float(args.budget)
    item_timeout = float(args.item_timeout)
    started = time.monotonic()
    stamp = datetime.now().astimezone().strftime("%H%M%S")
    logger = RunLogger(root / "logs" / f"run-{day.isoformat()}-{stamp}.log")
    state_file = root / "state" / f"run-{day.isoformat()}.json"
    failures_file = root / "state" / f"failures-{day.isoformat()}.json"
    run_state = {"date": day.isoformat(), "items": {}, "runs": 0}
    if state_file.exists():
        try:
            run_state = json.loads(state_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    run_state["runs"] = int(run_state.get("runs", 0)) + 1
    run_state["started_at"] = datetime.now(timezone.utc).isoformat()
    run_state["budget_seconds"] = budget
    logger.log(f"run-daily 开始 date={day.isoformat()} budget={budget:.0f}s item_timeout={item_timeout:.0f}s 第{run_state['runs']}次运行")

    fa = load_sibling("fetch_article")
    bc = load_sibling("bili_cc")

    def save_state():
        run_state["updated_at"] = datetime.now(timezone.utc).isoformat()
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text(json.dumps(run_state, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    # ① 投喂归档（幂等：同 zip 重跑只报 duplicate；第3轮起先落盘存档＋消息级去重）
    if args.zip:
        code, ingest = call_captured(
            command_ingest_zip, root=str(root), zip=args.zip, date=day.isoformat(),
            archive_dir=getattr(args, "archive_dir", None),
            no_archive=getattr(args, "no_archive", False),
        )
        if code != 0:
            logger.log(f"步骤① ingest-zip 失败：{ingest.get('error')}")
            emit({"ok": False, "error": ingest.get("error"), "log": str(logger.path)})
            logger.close()
            return 1
        logger.log(f"步骤① ingest-zip：duplicate={ingest.get('duplicate')} sha256={ingest.get('sha256', '')[:12]}…")
        arch = ingest.get("archive")
        if arch:
            logger.log(
                f"步骤① 落盘存档：{arch['result']}；新增消息 {arch['new_messages']}；"
                f"重复跳过 {arch['duplicate_messages']}；附件新/重 "
                f"{arch['attachments'].get('new', 0)}/{arch['attachments'].get('dup', 0)}"
            )

    # ② 条目清单
    items_file = root / "state" / f"items-{day.isoformat()}.jsonl"
    items = read_jsonl(items_file)
    if not items:
        logger.log("步骤② 无条目：请先 ingest-zip 投喂。")
        emit({"ok": False, "error": "当天没有条目清单，请先投喂 zip。", "log": str(logger.path)})
        logger.close()
        return 1

    # ③ 去重（批内＋跨天）；自登记（first_id==自身）视为已处理过，进入续跑判定
    code, dedupe = call_captured(command_dedupe_items, file=str(items_file), root=str(root), commit=True)
    if code != 0:
        logger.log(f"步骤③ 去重失败：{dedupe.get('error')}")
        emit({"ok": False, "error": dedupe.get("error"), "log": str(logger.path)})
        logger.close()
        return 1
    by_id = {item["id"]: item for item in items}
    dup_self = [d for d in dedupe["duplicates"] if d["first_id"] == d["id"]]
    dup_other = [d for d in dedupe["duplicates"] if d["first_id"] != d["id"]]
    process_ids = list(dedupe["unique_ids"]) + [d["id"] for d in dup_self]
    logger.log(
        f"步骤②③ 条目{len(items)}；唯一{len(dedupe['unique_ids'])}；"
        f"批内/跨天重复{len(dup_other)}；自登记续跑{len(dup_self)}"
    )
    for dup in dup_other:
        item = by_id.get(dup["id"])
        if item and not extract_path(root, day, dup["id"]).exists():
            write_extract(root, day, item, {
                "status": "重复", "tool": "dedupe-items（批内＋跨天）",
                "text": "", "first_id": dup["first_id"],
                "evidence": [f"与 {dup['first_id']} 同键（{dup['key_kind']}），保留首次来源，不重复抓取。"],
                "limits": "",
            })

    # ④ 逐条抽取：已完成跳过（幂等/续跑），单条失败隔离，预算用尽即停
    processed = skipped_done = failed = pending = 0
    for item_id in process_ids:
        item = by_id.get(item_id)
        if item is None:
            continue
        target = extract_path(root, day, item_id)
        prior = run_state["items"].get(item_id, {})
        if target.exists() and prior.get("status") != "failed":
            skipped_done += 1
            run_state["items"][item_id] = {"status": "done", "seconds": prior.get("seconds", 0), "resumed": True}
            continue
        if time.monotonic() - started > budget:
            pending += 1
            run_state["items"][item_id] = {"status": "pending"}
            continue
        item_started = time.monotonic()
        try:
            payload = extract_one_item(root, day, item, config, item_timeout, fa, bc)
            write_extract(root, day, item, payload)
            seconds = round(time.monotonic() - item_started, 2)
            run_state["items"][item_id] = {"status": "done", "seconds": seconds}
            processed += 1
            extra = f" level={payload['subtitle_level']} lan={payload.get('subtitle_lan')}" if "subtitle_level" in payload else ""
            logger.log(f"{item_id} {item.get('type')} {item.get('carrier', '')} → {payload['status']}{extra} {seconds}s")
        except Exception as exc:  # 单条失败隔离：不影响其余条目
            seconds = round(time.monotonic() - item_started, 2)
            error = f"{type(exc).__name__}: {exc}"
            write_extract(root, day, item, {
                "status": "无法访问", "tool": "run-daily", "text": "",
                "error": error, "evidence": [item.get("url") or item.get("path") or ""],
                "limits": "单条失败已隔离；重跑 run-daily 会重试本条。",
            })
            run_state["items"][item_id] = {"status": "failed", "seconds": seconds, "error": error}
            failed += 1
            logger.log(f"{item_id} {item.get('type')} {item.get('carrier', '')} → 失败（已隔离）：{error} {seconds}s")
        save_state()

    # ⑤ 失败清单（始终落盘，空也要可见）
    failures = [
        {"id": item_id, **info}
        for item_id, info in run_state["items"].items()
        if info.get("status") == "failed"
    ]
    failures_file.parent.mkdir(parents=True, exist_ok=True)
    failures_file.write_text(json.dumps({"date": day.isoformat(), "failures": failures}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    # ⑥ 日摘：只在缺失时生成草稿（幂等，不覆盖 Agent 精修稿）
    daily_file = root / "daily" / f"{day.isoformat()}.md"
    daily_created = False
    extracts_today = []
    for path in sorted((root / "memory" / "extracts" / day.isoformat()).glob("*.json")):
        try:
            extracts_today.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            continue
    stats = {
        "total": len(items), "unique": len(process_ids), "duplicate": len(dup_other),
        "read": sum(1 for e in extracts_today if str(e.get("status", "")).startswith("全文已读")),
        "failed": len(failures), "elapsed": round(time.monotonic() - started, 1),
    }
    # 可见降级待办：含本次与续跑跳过的已标记条目（幂等重建）
    todo = [
        {"id": e["id"], "action": e["needs_action"],
         "hint": "运行 po-wan-juan\\scripts\\edge-debug-helper.ps1（需确认重启 Edge）或在主 Edge 登录 B站后重跑 run-daily"}
        for e in extracts_today if e.get("needs_action")
    ]
    failures_file.write_text(json.dumps(
        {"date": day.isoformat(), "failures": failures, "todo": todo},
        ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    if todo:
        logger.log(f"待办：{len(todo)} 条标「需B站登录/需开启Edge调试端口」，降级链已继续（AI字幕→本地ASR→无字幕）；开启端口/登录后重跑可补 CC。")
    if not daily_file.exists():
        daily_file.parent.mkdir(parents=True, exist_ok=True)
        daily_file.write_text(auto_daily_draft(root, day, extracts_today, stats, paths={
            "daily": str(daily_file), "log": str(logger.path),
            "failures": str(failures_file),
            "extracts": str(root / "memory" / "extracts" / day.isoformat()),
            "evidence": str(root / "archive" / day.isoformat()),
        }), encoding="utf-8")
        daily_created = True
    code, validation = call_captured(command_validate_daily, file=str(daily_file), limit=DAILY_LIMIT)
    body_status = daily_body_status(root, day)
    if body_status == "placeholder":
        logger.log("日摘正文为占位草稿（draft_is_placeholder=true）：须由 Agent 先读 profile/coach-profile.json，"
                   "按「个人认知教练」写法撰写正文并通过 validate-daily 后交付。")

    # ⑦ notes：只在缺失时写（不覆盖历史记录）
    notes_file = root / "notes" / f"{day.isoformat()}.md"
    if not notes_file.exists():
        notes_file.parent.mkdir(parents=True, exist_ok=True)
        notes_file.write_text(
            f"# {day.isoformat()} · 处理清单\n\n"
            f"- 收到 {stats['total']} 条；唯一 {stats['unique']}；批内/跨天重复 {stats['duplicate']}。\n"
            f"- 完整抽取 {stats['read']}；失败 {stats['failed']}；耗时 {stats['elapsed']} 秒。\n"
            f"- 日志：{logger.path}\n- 失败清单：{failures_file}\n",
            encoding="utf-8",
        )

    elapsed = round(time.monotonic() - started, 1)
    run_state["finished_at"] = datetime.now(timezone.utc).isoformat()
    run_state["last_elapsed_seconds"] = elapsed
    save_state()
    logger.log(
        f"预算报告：已用 {elapsed}s / {budget:.0f}s；本次处理 {processed}；跳过已完成 {skipped_done}；"
        f"失败 {failed}；待续 {pending}"
    )
    if pending:
        logger.log(f"预算用尽：剩余 {pending} 条标记 pending，重跑 run-daily 只补未完成项。")
    logger.log(f"run-daily 结束 elapsed={elapsed}s daily={daily_file.name} created={daily_created} validate_ok={validation['ok']}")

    # ⑧ 结果弹窗（--notify，默认关闭）：先写结果摘要，再调 show-result.ps1；失败不影响流水线结果
    if getattr(args, "notify", False):
        try:
            _, summary = call_captured(
                command_daily_summary, root=str(root), date=day.isoformat(),
                agent_seconds=getattr(args, "agent_seconds", None),
                archive_dir=getattr(args, "archive_dir", None),
            )
            logger.log(f"--notify：结果摘要已写 {summary['summary_path']}")
            script = Path(__file__).resolve().parent / "show-result.ps1"
            if sys.platform == "win32" and script.exists():
                engine = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
                completed = subprocess.run(
                    [str(engine), "-NoProfile", "-ExecutionPolicy", "Bypass",
                     "-File", str(script), "-SummaryPath", summary["summary_path"]],
                    timeout=7200,
                )
                logger.log(f"--notify：结果弹窗退出码 {completed.returncode}")
            else:
                popup = show_result_popup(summary, summary["summary_path"])
                logger.log(f"--notify：非 Windows 结果提示 method={popup['method']} shown={popup['shown']}")
        except Exception as exc:  # 弹窗失败不改变 run-daily 的成败
            logger.log(f"--notify：结果弹窗失败（不影响流水线结果）：{type(exc).__name__}: {exc}")

    logger.close()
    emit({
        "ok": True, "version": VERSION, "date": day.isoformat(),
        "total": stats["total"], "unique": stats["unique"], "duplicate_cross": stats["duplicate"],
        "processed": processed, "skipped_done": skipped_done, "failed": failed, "pending": pending,
        "todo": len(todo),
        "read_full": stats["read"], "elapsed_seconds": elapsed, "budget_seconds": budget,
        "daily": str(daily_file), "daily_created": daily_created, "daily_valid": validation["ok"],
        "draft_is_placeholder": body_status == "placeholder",
        "writing_brief": writing_brief(root, "daily"),
        "failures_file": str(failures_file), "log": str(logger.path), "run_state": str(state_file),
        "resume": "重跑同一命令即可续跑：已完成条目跳过，失败条目重试，pending 条目补做。",
    })
    return 0


def latest_run_state(root: Path) -> dict | None:
    candidates = sorted((root / "state").glob("run-*.json"))
    if not candidates:
        return None
    try:
        return json.loads(candidates[-1].read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


# ---- 第5轮 t53u：结果摘要 daily-summary（供 show-result.ps1 弹窗与人类核对） ----

# 计数口径：articles=文章类链接；image_text=公众号图文/纯图与其他图文；
# videos=B站/视频号链接与视频文件；notes=随笔；images=存档记录 attachments.new。
ARTICLE_CARRIERS = {"公众号文章", "知乎", "网页链接", "个人网页", "课程主页"}
IMAGE_TEXT_CARRIERS = {"公众号图文/纯图", "其他图文"}
VIDEO_CARRIERS = {"B站视频", "视频号", "视频文件"}


def command_daily_summary(args: argparse.Namespace) -> int:
    """写 state/summary-<date>.json 并打印：耗时、新消息时间范围、四类计数与路径。

    范围取存档 `_入档记录.jsonl` 里本次 zip（ingest-log 当天最后一条 kind=zip）的
    files[].min/max；全重复/已存在跳过 → range 为 null。当日 items 可能含此前遗留，
    **只统计 message_time 落在新范围内的条目**，其余计入 excluded_stale。
    """
    root = root_path(args.root)
    day = parse_day(args.date, root)
    config = load_config(root)
    ca = load_sibling("chat_archive")

    ingest_entries = [e for e in read_jsonl(root / "state" / "ingest-log.jsonl")
                      if e.get("kind") == "zip" and e.get("date") == day.isoformat()]
    latest = ingest_entries[-1] if ingest_entries else None
    zip_sha = (latest or {}).get("sha256")

    archive_dir = resolve_archive_dir(config, args, ca)
    record = None
    if archive_dir is not None and zip_sha:
        records = [r for r in read_jsonl(archive_dir / "_入档记录.jsonl")
                   if r.get("zip_sha256") == zip_sha]
        record = records[-1] if records else None

    range_start = range_end = None
    messages_new = messages_dup = images = 0
    archive_files: list[dict] = []
    if record:
        messages_new = int(record.get("new_messages", 0))
        messages_dup = int(record.get("duplicate_messages", 0))
        images = int((record.get("attachments") or {}).get("new", 0))
        mins = [f["min"] for f in record.get("files", []) if f.get("min")]
        maxs = [f["max"] for f in record.get("files", []) if f.get("max")]
        if mins and maxs:
            range_start, range_end = min(mins), max(maxs)
        archive_files = [
            {"name": f.get("name"), "path": f.get("archived_path"), "status": f.get("status"),
             "min": f.get("min"), "max": f.get("max"),
             "new": f.get("new", 0), "dup": f.get("dup", 0)}
            for f in record.get("files", [])
        ]

    items = read_jsonl(root / "state" / f"items-{day.isoformat()}.jsonl")
    # 入档 min/max 为分钟精度：末端补到 :59，避免同分钟带秒的消息被误排除
    start_dt = datetime.strptime(range_start, "%Y-%m-%d %H:%M") if range_start else None
    end_dt = datetime.strptime(range_end, "%Y-%m-%d %H:%M").replace(second=59) if range_end else None
    counts = {"articles": 0, "image_text": 0, "videos": 0, "notes": 0}
    excluded_stale = in_range = 0
    for item in items:
        dt = None
        raw_time = item.get("message_time")
        if raw_time and start_dt is not None:
            dt, _ = ca.resolve_time(str(raw_time), day)
        if dt is None or not (start_dt <= dt <= end_dt):
            excluded_stale += 1
            continue
        in_range += 1
        carrier = item.get("carrier", "")
        kind = item.get("type")
        if kind == "link" and carrier in ARTICLE_CARRIERS:
            counts["articles"] += 1
        elif kind == "link" and carrier in IMAGE_TEXT_CARRIERS:
            counts["image_text"] += 1
        elif carrier in VIDEO_CARRIERS:
            counts["videos"] += 1
        elif kind == "note":
            counts["notes"] += 1

    elapsed = None
    run_state_file = root / "state" / f"run-{day.isoformat()}.json"
    if run_state_file.exists():
        try:
            elapsed = json.loads(run_state_file.read_text(encoding="utf-8")).get("last_elapsed_seconds")
        except (OSError, json.JSONDecodeError):
            pass

    summary_file = root / "state" / f"summary-{day.isoformat()}.json"
    summary = {
        "ok": True, "version": VERSION, "date": day.isoformat(),
        "elapsed_pipeline_seconds": elapsed,
        "agent_seconds": getattr(args, "agent_seconds", None),
        "range_start": range_start, "range_end": range_end,
        "messages_new": messages_new, "messages_dup": messages_dup,
        "articles": counts["articles"], "image_text": counts["image_text"],
        "videos": counts["videos"], "notes": counts["notes"], "images": images,
        "items_total": len(items), "items_in_range": in_range,
        "excluded_stale": excluded_stale,
        "data_root": str(root),
        "daily_path": str(root / "daily" / f"{day.isoformat()}.md"),
        "body_status": daily_body_status(root, day),
        "archive_files": archive_files,
        "archive_dir": str(archive_dir) if archive_dir is not None else None,
        "zip_sha_prefix": (zip_sha or "")[:12] or None,
        "summary_path": str(summary_file),
        "rule": ("只统计 message_time 落在本次入档新消息范围内的条目；excluded_stale 为被排除的"
                 "遗留/无时间条目数。images 取存档记录 attachments.new；全重复时 range 为 null。"
                 "body_status：日报正文含【待撰写】占位/缺失/空白为 placeholder，已撰写为 final。"),
    }
    summary_file.parent.mkdir(parents=True, exist_ok=True)
    summary_file.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    emit(summary)
    return 0


# ---- v1.1.0：跨平台结果弹窗 + finish-daily（写完→硬性验收→结果摘要→一次弹窗） ----

POPUP_TITLE = "破万卷·今日结果"


def format_duration(seconds: float) -> str:
    total = int(round(float(seconds)))
    minutes, rest = divmod(total, 60)
    return f"{minutes} 分 {rest} 秒" if minutes else f"{rest} 秒"


def display_daily_path(summary: dict, root: Path | None = None) -> str | None:
    """展示用日报路径：优先成果夹下「每日日报」目录连接，否则用 summary.daily_path。"""
    raw = summary.get("daily_path")
    day = summary.get("date")
    data_root = root or summary.get("data_root")
    if not data_root and raw:
        p = Path(str(raw))
        if p.parent.name == "daily":
            data_root = p.parent.parent
    if data_root and day:
        human = Path(str(data_root)).parent / "每日日报" / f"{day}.md"
        if human.exists():
            return str(human)
    return str(raw) if raw else None


def result_message(summary: dict, root: Path | None = None) -> str:
    """与 show-result.ps1 的 Get-ResultMessage 同一份文案（耗时/时间范围/计数/路径）。"""
    lines = []
    elapsed, agent = summary.get("elapsed_pipeline_seconds"), summary.get("agent_seconds")
    if elapsed is not None and agent is not None:
        lines.append(f"本次耗时：脚本 {elapsed} 秒；端到端 {format_duration(agent)}")
    elif elapsed is not None:
        lines.append(f"本次耗时：脚本 {elapsed} 秒")
    elif agent is not None:
        lines.append(f"本次耗时：端到端 {format_duration(agent)}")
    else:
        lines.append("本次耗时：未记录")
    if summary.get("range_start") and summary.get("range_end"):
        lines.append(f"分析时间范围：{summary['range_start']} 至 {summary['range_end']}")
    else:
        lines.append("分析时间范围：本次无新增消息（全部重复或无时间范围）")
    lines.append(
        f"共 {summary.get('messages_new', 0)} 条消息（新增）：文章 {summary.get('articles', 0)} 篇、"
        f"图文 {summary.get('image_text', 0)} 条、视频 {summary.get('videos', 0)} 个、"
        f"随笔 {summary.get('notes', 0)} 条、贴图 {summary.get('images', 0)} 张"
    )
    lines.append(f"去重跳过 {summary.get('messages_dup', 0)} 条")
    if summary.get("body_status") == "placeholder":
        lines.append("正文待 Agent 撰写")
    shown = display_daily_path(summary, root=root)
    if shown:
        lines.append(f"日报：{shown}")
    lines.append("")
    lines.append("请选择：查看今日日报（默认） / 打开所在文件夹并复制路径 / 今天先不看。")
    return "\n".join(lines)


def popup_method(env: dict | None = None) -> str:
    """选择弹窗方式：POWANJUAN_POPUP=auto|windows|macos|linux|stdout|none 可强制。"""
    env = os.environ if env is None else env
    forced = (env.get("POWANJUAN_POPUP") or "auto").strip().lower()
    if forced != "auto":
        return forced
    if sys.platform == "win32":
        return "windows"
    if sys.platform == "darwin" and shutil.which("osascript"):
        return "macos"
    if sys.platform.startswith("linux") and shutil.which("notify-send") and (
            env.get("DISPLAY") or env.get("WAYLAND_DISPLAY")):
        return "linux"
    return "stdout"


def popup_window_visible(title: str) -> bool:
    """Windows：桌面上是否存在标题包含 title 的可见顶层窗口（弹窗落地校验用）。"""
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        user32 = ctypes.windll.user32
        proc_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        found: list[int] = []

        def _cb(hwnd, _lparam):
            if user32.IsWindowVisible(hwnd):
                length = user32.GetWindowTextLengthW(hwnd)
                if length:
                    buf = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buf, length + 1)
                    if title in buf.value:
                        found.append(hwnd)
            return True

        user32.EnumWindows(proc_type(_cb), 0)
        return bool(found)
    except Exception:
        return False


def show_result_popup(summary: dict, summary_path: str) -> dict:
    """弹一次「破万卷·今日结果」系统窗；不阻塞 Agent（Windows/macOS 后台拉起）。
    Windows＝show-result.ps1（三选项：查看今日日报／打开所在文件夹并复制路径／今天先不看）；macOS＝osascript；Linux＝notify-send；
    其余（无桌面、CI、远程终端）＝只把同一份文案放进输出 JSON 的 message，由 Agent 原样转给用户。"""
    message = result_message(summary)
    method = popup_method()
    info = {"method": method, "title": POPUP_TITLE, "message": message, "shown": False, "verified": False}
    try:
        if method == "windows":
            script = Path(__file__).resolve().parent / "show-result.ps1"
            engine = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
            # 只用 CREATE_NEW_PROCESS_GROUP。实测带 DETACHED_PROCESS 时，show-result.ps1 的 WinForms
            # 宿主进程会在几秒内自行退出、窗口从不出现，而 Popen 不报错——旧版因此长期误报 shown=true。
            flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            proc = subprocess.Popen([str(engine), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script),
                                     "-SummaryPath", summary_path], creationflags=flags)
            info["pid"] = proc.pid
            # 落地校验：窗口真的出现在桌面上才算 shown；否则退回 stdout，由 Agent 把文案转给用户
            deadline = time.time() + 12.0
            while time.time() < deadline:
                if proc.poll() is not None:
                    break
                if popup_window_visible(POPUP_TITLE):
                    info["shown"] = True
                    info["verified"] = True
                    break
                time.sleep(0.4)
            if not info["shown"]:
                if proc.poll() is None:
                    with contextlib.suppress(Exception):
                        proc.kill()
                info.update({
                    "method": "stdout",
                    "shown": False,
                    "verified": False,
                    "error": "结果窗未在 12 秒内出现在桌面（进程已退出或窗口不可见），已退回 stdout 文案",
                })
        elif method == "macos":
            esc = message.replace("\\", "\\\\").replace('"', '\\"')
            subprocess.Popen(["osascript", "-e",
                              f'display dialog "{esc}" with title "{POPUP_TITLE}" buttons {{"好"}} default button 1'])
            info["shown"] = True
        elif method == "linux":
            subprocess.run(["notify-send", "-a", "破万卷", POPUP_TITLE, message], timeout=15, check=False)
            info["shown"] = True
        elif method == "none":
            pass
        else:
            info["method"] = "stdout"
    except Exception as exc:  # 弹窗失败不影响结果：退回 stdout 文案
        info.update({"method": "stdout", "shown": False, "error": f"{type(exc).__name__}: {exc}"})
    return info


FAIL_POPUP_TITLE = "破万卷·今日结果（未通过）"


def fail_message(day: date, daily_file: Path, violations: list | None, error: str | None = None) -> str:
    """3 轮仍不通过时弹窗/stdout 使用的文案：只报规则，不回显日报正文。"""
    lines = ["破万卷今日日报未通过校验，尚未交付。", f"日期：{day.isoformat()}", f"日报：{daily_file}"]
    if error:
        lines.append(str(error))
    rules = []
    for item in violations or []:
        if isinstance(item, dict):
            name = item.get("rule") or item.get("name") or ""
            hint = item.get("hint") or item.get("message") or ""
            rules.append(f"- {name}：{hint}".rstrip("："))
        else:
            rules.append(f"- {item}")
    if rules:
        lines.append("修改 3 轮后仍卡在以下规则：")
        lines.extend(rules)
    else:
        lines.append("修改 3 轮后仍未通过，但未返回具体规则名。")
    lines.append("请按 references/coach-writing-standard.md 改正文后，再运行 finish-daily（不要加 --give-up）。")
    return "\n".join(lines)


def show_fail_popup(message: str) -> dict:
    """弹一次失败系统窗；不阻塞 Agent。Windows 走 show-result.ps1 -FailPath。"""
    method = popup_method()
    info = {"method": method, "title": FAIL_POPUP_TITLE, "message": message, "shown": False}
    try:
        if method == "windows":
            script = Path(__file__).resolve().parent / "show-result.ps1"
            engine = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
            fail_path = Path(os.environ.get("TEMP") or os.environ.get("TMP") or ".") / "powanjuan-fail-popup.txt"
            fail_path.write_text(message, encoding="utf-8")
            flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            subprocess.Popen([str(engine), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script),
                              "-FailPath", str(fail_path)], creationflags=flags)
            info["shown"] = True
        elif method == "macos":
            esc = message.replace("\\", "\\\\").replace('"', '\\"')
            subprocess.Popen(["osascript", "-e",
                              f'display dialog "{esc}" with title "{FAIL_POPUP_TITLE}" buttons {{"好"}} default button 1'])
            info["shown"] = True
        elif method == "linux":
            subprocess.run(["notify-send", "-a", "破万卷", FAIL_POPUP_TITLE, message], timeout=15, check=False)
            info["shown"] = True
        elif method == "none":
            pass
        else:
            info["method"] = "stdout"
    except Exception as exc:  # 弹窗失败不影响结果：退回 stdout 文案
        info.update({"method": "stdout", "shown": False, "error": f"{type(exc).__name__}: {exc}"})
    return info


def command_finish_daily(args: argparse.Namespace) -> int:
    """每天收尾唯一入口：硬性验收（--strict）→ 结果摘要 → 一次系统弹窗。
    验收不通过：退出码 2，返回 violations（只给规则名/提示/序号），默认不写摘要、不弹窗。
    加 --give-up 表示已改 3 轮仍不通过：同样不交付，但弹一次失败系统窗告诉卡在哪条规则。"""
    root = root_path(args.root)
    day = parse_day(args.date, root)
    daily_file = root / "daily" / f"{day.isoformat()}.md"
    give_up = bool(getattr(args, "give_up", False))
    no_popup = bool(getattr(args, "no_popup", False))

    def _reject(payload: dict, violations=None, error: str | None = None) -> int:
        if give_up:
            message = fail_message(day, daily_file, violations, error=error)
            payload["popup"] = ({"method": "none", "shown": False, "title": FAIL_POPUP_TITLE, "message": message}
                                if no_popup else show_fail_popup(message))
        emit(payload)
        return 2

    if not daily_file.is_file():
        return _reject({"ok": False, "stage": "validate",
                        "error": f"日报不存在：{daily_file}；先 run-daily 再撰写正文。"},
                       error=f"日报不存在：{daily_file}；先 run-daily 再撰写正文。")
    code, validation = call_captured(command_validate_daily, file=str(daily_file),
                                     limit=args.limit, strict=True)
    if code != 0:
        return _reject({"ok": False, "stage": "validate", "version": VERSION, "daily": str(daily_file),
                        "violations": validation.get("violations", []),
                        "count_non_whitespace": validation.get("count_non_whitespace"),
                        "next": "按 violations 的提示改写正文（对照 references/gold/），再重跑 finish-daily；通过前不得交付。"},
                       violations=validation.get("violations", []))
    _, summary = call_captured(command_daily_summary, root=str(root), date=day.isoformat(),
                               agent_seconds=args.agent_seconds, archive_dir=args.archive_dir)
    popup = {"method": "none", "shown": False, "message": result_message(summary)} if args.no_popup \
        else show_result_popup(summary, summary["summary_path"])
    emit({"ok": True, "version": VERSION, "date": day.isoformat(), "daily": str(daily_file),
          "count_non_whitespace": validation.get("count_non_whitespace"),
          "summary_path": summary["summary_path"], "popup": popup,
          "deliver": "对话里只贴「## 今日摘要」正文（原样）＋日报路径；popup.method=stdout 时把 popup.message 一并贴出。"})
    return 0


def command_doctor(args: argparse.Namespace) -> int:
    root = root_path(args.root)
    config = load_config(root)
    checks: dict = {"python": {"ok": True, "version": sys.version.split()[0]}}
    ytdlp = shutil.which("yt-dlp")
    if ytdlp:
        try:
            completed = subprocess.run([ytdlp, "--version"], capture_output=True, text=True, timeout=20)
            checks["yt_dlp"] = {"ok": completed.returncode == 0, "version": completed.stdout.strip()}
        except Exception as exc:
            checks["yt_dlp"] = {"ok": False, "error": str(exc)}
    else:
        checks["yt_dlp"] = {"ok": False, "hint": "未安装 yt-dlp（仅诊断用；B站字幕走 CDP，不依赖它）"}
    hints: list[str] = []
    if not args.skip_browser:
        bc = load_sibling("bili_cc")
        bili = bili_settings(root, config)
        profile = Path(bili["profile_dir"]) if bili.get("profile_dir") else None
        detection = bc.detect_browsers(profile, bili.get("connect_port"))
        checks["browsers"] = detection.get("browsers", {})
        hints.extend(detection.get("hints", []))
        login = detection.get("dedicated_login") or {}
        checks["bili_login"] = login
        if not login.get("login"):
            hints.append(
                "B站登录态不可用：运行 po-wan-juan\\scripts\\edge-debug-helper.ps1 开启主 Edge 调试端口"
                "（需确认重启 Edge），并在 Edge 里确认 B站已登录；方案A兜底需先 bili_cc.py login --profile-dir <专用档>。"
            )
    last_run = latest_run_state(root)
    failures = None
    if last_run:
        failures_file = root / "state" / f"failures-{last_run.get('date')}.json"
        if failures_file.exists():
            try:
                failures = json.loads(failures_file.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                pass
    emit({
        "ok": all(c.get("ok", True) for c in checks.values() if isinstance(c, dict)),
        "version": VERSION, "root": str(root), "checks": checks,
        "last_run": last_run, "failures": failures, "hints": hints,
    })
    return 0


def command_migrate_config(args: argparse.Namespace) -> int:
    """补齐 v1.0.0 所需配置字段；不覆盖已有值，不删除任何字段。"""
    root = root_path(args.root)
    config = load_config(root)
    added = []
    if config.get("version") != VERSION:
        config["version"] = VERSION
        added.append("version")
    for key, default in (("feed_format", "zip"), ("schema_version", SCHEMA_VERSION)):
        if key not in config:
            config[key] = default
            added.append(key)
    if "daily_loop" not in config:
        config["daily_loop"] = dict(DAILY_LOOP_DEFAULTS)
        added.append("daily_loop")
    if "bili" not in config:
        config["bili"] = {
            "profile_dir": str(root / "runtime" / "bili-edge-profile"),
            "connect_port": 9222, "prefer": "cc",
        }
        added.append("bili")
    elif config["bili"].get("connect_port") is None:
        # 第2轮 t43u：方案B（主 Edge CDP 9222）为默认；null 视为未设置，补默认值
        config["bili"]["connect_port"] = 9222
        added.append("bili.connect_port")
    if config.get("archive_dir") is None:  # 缺失或 init 写入的 null＝未设置；""/false＝显式禁用
        # 第3轮 t44u：落盘存档目录（仓库外）。默认取每用户默认文件（仓库外），
        # 或 --archive-dir 显式指定；都没有则保持缺失（本次不落盘存档）。
        ca = load_sibling("chat_archive")
        value = getattr(args, "archive_dir", None) or ca.default_archive_dir()
        if value is not None:
            config["archive_dir"] = str(value)
            added.append("archive_dir")
    # 第6轮 t55u：旧目录补建本地画像空白模板；已存在绝不覆盖。
    if write_if_absent(root / COACH_PROFILE_RELATIVE, coach_profile_template_json()):
        added.append("profile/coach-profile.json")
    save_config(root, config)
    emit({"ok": True, "version": VERSION, "added": added, "config": str(root / "config.json")})
    return 0


def command_coach_profile(args: argparse.Namespace) -> int:
    """第6轮：只报告本地画像的路径与填写状态，绝不打印或返回画像内容。"""
    root = root_path(args.root)
    path = root / COACH_PROFILE_RELATIVE
    exists = path.is_file()
    parse_ok = True
    filled_fields: list[str] = []
    missing_fields: list[str] = list(COACH_PROFILE_FIELDS)
    if exists:
        data = None
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            if not isinstance(data, dict):
                data = None
                parse_ok = False
        except (OSError, ValueError):
            # JSONDecodeError 是 ValueError 子类；不回显异常文本，避免带出文件内容。
            parse_ok = False
        if parse_ok and data is not None:
            filled_fields = []
            missing_fields = []
            for field in COACH_PROFILE_FIELDS:
                value = data.get(field)
                if isinstance(value, str):
                    filled = bool(value.strip())
                elif isinstance(value, list):
                    filled = len(value) > 0
                else:
                    filled = value is not None
                (filled_fields if filled else missing_fields).append(field)
    filled = exists and parse_ok and not missing_fields
    emit({
        "ok": True,
        "path": str(path),
        "exists": exists,
        "parse_ok": parse_ok,
        "filled": filled,
        "filled_fields": filled_fields,
        "missing_fields": missing_fields,
        "privacy": "本命令只报告路径与字段填写状态，不打印画像内容；画像文件绝不进公开仓库。",
        "next": ("画像已填写：撰写日报/周报前先读它。" if filled else
                 "画像缺失或空白：运行 init / migrate-config 生成空白模板后由用户填写；"
                 "撰写日报/周报时先读该文件，缺失或空白则按通用定位写并提示用户补全。"),
    })
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=f"破万卷本地数据工具 v{VERSION}")
    parser.add_argument("--version", action="version", version=VERSION)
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

    ingest_zip = sub.add_parser("ingest-zip", help="归档并安全解压每日投喂 zip；先落盘存档（消息级去重），以存档新消息文件拆条")
    ingest_zip.add_argument("--root", required=True)
    ingest_zip.add_argument("--zip", required=True,
                            help="每日微信聊天导出 zip 的路径；可直接粘贴（带/不带引号、含中文空格均可）")
    ingest_zip.add_argument("--date", help="YYYY-MM-DD，默认按配置时区取当天")
    ingest_zip.add_argument("--archive-dir", help="落盘存档目录（覆盖 config.archive_dir 与产品默认）")
    ingest_zip.add_argument("--no-archive", action="store_true", help="本次禁用落盘存档（仅走数据目录归档）")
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

    validate = sub.add_parser("validate-daily", help="校验日报正文≤400字＋新格式禁用语句（书名号/计数/建议精读类/可略过类/占位）；旧格式兼容")
    validate.add_argument("--file", required=True)
    validate.add_argument("--limit", type=int, default=DAILY_LIMIT)
    validate.add_argument("--strict", action="store_true",
                          help="v1.1.0 硬性验收：个人认知教练标准（先判断/落到你/一个小动作/无清单无链接/必须有今日材料）")
    validate.set_defaults(func=command_validate_daily)

    finish = sub.add_parser("finish-daily", help="v1.3.0 每日收尾：--strict 验收通过→结果摘要→一次系统弹窗（三选项）；--give-up 在 3 轮仍不过时弹失败窗")
    finish.add_argument("--root", required=True)
    finish.add_argument("--date", help="YYYY-MM-DD，默认按配置时区取当天")
    finish.add_argument("--limit", type=int, default=DAILY_LIMIT)
    finish.add_argument("--agent-seconds", type=float, default=None, help="端到端耗时（秒），含阅读与撰写")
    finish.add_argument("--archive-dir", help="落盘存档目录（覆盖 config.archive_dir）")
    finish.add_argument("--no-popup", action="store_true", help="只验收与写摘要，不弹窗（测试/批处理）")
    finish.add_argument("--give-up", action="store_true", help="已改 3 轮仍不通过：不交付，但弹系统窗告知卡在哪条规则")
    finish.set_defaults(func=command_finish_daily)

    prompt = sub.add_parser("print-daily-prompt", help="打印给 Agent 的完整每日执行卡（填入 Skill 目录、数据目录、日期、zip）")
    prompt.add_argument("--root", help="数据根目录；省略则保留占位符")
    prompt.add_argument("--skill-dir", help="Skill 安装目录，默认本包 po-wan-juan 目录")
    prompt.add_argument("--date", help="YYYY-MM-DD，默认按配置时区取当天")
    prompt.add_argument("--zip", help="今天的微信导出 zip 路径")
    prompt.add_argument("--auto-zip", action=argparse.BooleanOptionalAction, default=True,
                        help="未指定 --zip 时自动在 WeChatBridge 收件箱找当天最新导出（默认开启；--no-auto-zip 关闭）")
    prompt.add_argument("--json", dest="as_json", action="store_true", help="以 JSON 输出（含 text 字段）")
    prompt.set_defaults(func=command_print_daily_prompt)

    coach = sub.add_parser("coach-profile", help="只报告本地画像 profile/coach-profile.json 的路径与填写状态（不打印内容）")
    coach.add_argument("--root", required=True)
    coach.set_defaults(func=command_coach_profile)

    status = sub.add_parser("status", help="检查当天文件、档案确认状态、上次运行与失败清单")
    status.add_argument("--root", required=True)
    status.add_argument("--date", help="YYYY-MM-DD，默认按配置时区取当天")
    status.set_defaults(func=command_status)

    run_daily = sub.add_parser("run-daily", help="每日流水线：存档→归档→去重→逐条抽取→日摘草稿（幂等、可续跑、失败隔离、有预算）")
    run_daily.add_argument("--root", required=True)
    run_daily.add_argument("--zip", help="当天投喂 zip；可直接粘贴路径（带/不带引号）；已归档的同 zip 重跑只报 duplicate")
    run_daily.add_argument("--date", help="YYYY-MM-DD，默认按配置时区取当天")
    run_daily.add_argument("--budget", type=float, default=DEFAULT_BUDGET_SECONDS, help="本次运行总预算（秒），默认 1800")
    run_daily.add_argument("--item-timeout", type=float, default=DEFAULT_ITEM_TIMEOUT, help="单条抽取超时（秒），默认 90")
    run_daily.add_argument("--archive-dir", help="落盘存档目录（覆盖 config.archive_dir 与产品默认）")
    run_daily.add_argument("--no-archive", action="store_true", help="本次禁用落盘存档")
    run_daily.add_argument("--notify", action="store_true",
                           help="结束后写结果摘要并弹「破万卷·今日结果」窗（默认关闭；Windows/macOS/Linux/stdout）；正式交付请用 finish-daily")
    run_daily.set_defaults(func=command_run_daily)

    daily_summary = sub.add_parser("daily-summary", help="写 state/summary-<date>.json 结果摘要：耗时/新消息范围/四类计数/路径（只统计新范围内条目）")
    daily_summary.add_argument("--root", required=True)
    daily_summary.add_argument("--date", help="YYYY-MM-DD，默认按配置时区取当天")
    daily_summary.add_argument("--agent-seconds", type=float, default=None,
                               help="可选：端到端耗时（秒），含 Agent 处理时间；不传则只报脚本耗时")
    daily_summary.add_argument("--archive-dir", help="落盘存档目录（覆盖 config.archive_dir 与产品默认）")
    daily_summary.set_defaults(func=command_daily_summary)

    archive_zip = sub.add_parser("archive-zip", help="只把单个聊天 zip 落盘存档（消息级去重、智能重命名、索引），源只读")
    archive_zip.add_argument("--zip", required=True, help="聊天 zip 路径；可直接粘贴（带/不带引号）")
    archive_zip.add_argument("--archive-dir", help="存档目录，默认产品默认目录")
    archive_zip.add_argument("--date", help="YYYY-MM-DD，相对时间/缺年份的锚定日（默认今天；zip 文件名含日期时优先）")
    archive_zip.set_defaults(func=command_archive_zip)

    backfill = sub.add_parser("archive-backfill", help="按时间顺序批量补录 zip（消息级去重），可写补录报告（只含计数/文件名/时间范围/哈希前缀）")
    backfill.add_argument("--source", required=True, help="来源目录（只读，仅复制）")
    backfill.add_argument("--pattern", default="*/files/*.zip", help="相对来源目录的 glob，默认 */files/*.zip")
    backfill.add_argument("--archive-dir", help="存档目录，默认产品默认目录")
    backfill.add_argument("--report", help="补录报告 .md 输出路径")
    backfill.set_defaults(func=command_archive_backfill)

    archive_index = sub.add_parser("archive-index", help="重建存档索引 _存档索引.md（合并覆盖/gap/overlap）")
    archive_index.add_argument("--archive-dir", help="存档目录，默认产品默认目录")
    archive_index.set_defaults(func=command_archive_index)

    doctor = sub.add_parser("doctor", help="自检：Python/yt-dlp/浏览器锁库与加密/B站登录态/上次运行/失败清单")
    doctor.add_argument("--root", required=True)
    doctor.add_argument("--skip-browser", action="store_true", help="跳过浏览器检测（更快）")
    doctor.set_defaults(func=command_doctor)

    migrate = sub.add_parser("migrate-config", help="补齐配置字段与本地画像空白模板（不覆盖已有值/文件）")
    migrate.add_argument("--root", required=True)
    migrate.add_argument("--archive-dir", help="落盘存档目录（写入 config.archive_dir；缺省取每用户默认文件）")
    migrate.set_defaults(func=command_migrate_config)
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
