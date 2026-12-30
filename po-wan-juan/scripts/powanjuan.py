#!/usr/bin/env python3
"""破万卷 v2.2.0：无第三方依赖的本地初始化、归档、去重、每日流水线、空日占位、自检、执行卡、候选稿升级与输出校验工具。"""

from __future__ import annotations

import argparse
import threading
from concurrent.futures import ThreadPoolExecutor
import glob
import contextlib
import hashlib
import html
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

VERSION = "2.2.0"
SCHEMA_VERSION = 1
DAILY_LIMIT = 450  # v2.0.1：极端上限硬门（>450 拦截）；偏好区间 350–400 字仅作软提示
DAILY_HARD_MIN = 300  # v2.0.1：极端下限硬门（<300 拦截）
DAILY_RECOMMENDED_MIN = 350
DAILY_RECOMMENDED_MAX = 400
DAILY_FLOOR = 350  # v2.0.1：摘要偏好字数下限（300–349 仅软提示，<300 极端拦截；传 0 关闭下限校验）
PURE_IMAGE_HTML_CHARS = 50  # v2.0.1：剥离 HTML 标签后纯文本少于此且含图，自动判待看图
SKILL_DIR = Path(__file__).resolve().parents[1]
DEFAULT_BUDGET_SECONDS = 1800
DEFAULT_ITEM_TIMEOUT = 90

# v1.2.0：每日执行卡。模板是单一信源的「给 Agent 的完整提示词」，占位符运行时填入。
RUN_CARD_TEMPLATE = SKILL_DIR / "references" / "daily-run-prompt.md"
PLACEHOLDER_SKILL_DIR = "<SKILL目录>"
PLACEHOLDER_DATA_ROOT = "<数据目录>"
PLACEHOLDER_ZIP = "<请附上今天的微信聊天导出 zip>"
WECHAT_ZIP_GLOB = "WeChatBridge/Inbox/Ready/*/files/聊天记录_{stamp}*.zip"


TOP_SENDER_RE = re.compile(r"^·(?P<name>\S.*?)\s*$")


def chat_senders(text: str) -> set[str]:
    """导出 txt 里顶层（不缩进）消息的发送者；合并转发里缩进的发送者不算。"""
    lines = text.splitlines()
    names: set[str] = set()
    for index, line in enumerate(lines[:-1]):
        if line[:1] in (" ", "\t", "\u3000"):
            continue
        match = TOP_SENDER_RE.match(line) or MSG_HEADER_RE.match(line.strip())
        nxt = lines[index + 1].strip()
        if match and (MSG_HEADER_RE.match(line.strip()) or REL_TIME_RE.match(nxt)):
            names.add(match.group("name") if "name" in match.groupdict() else match.group("sender"))
    return names


def zip_is_self_chat(path: Path) -> bool:
    """v1.5.0：只认「自己发给自己」的导出（所有顶层消息同一个发送者）。
    和别人的聊天绝不自动选进破万卷——那是别人的隐私，不是投喂。"""
    try:
        with zipfile.ZipFile(path) as zf:
            senders: set[str] = set()
            for name in zf.namelist():
                if name.lower().endswith((".txt", ".md")):
                    senders |= chat_senders(zf.read(name).decode("utf-8-sig", errors="replace"))
    except (OSError, zipfile.BadZipFile):
        return False
    return len(senders) <= 1


def ensure_self_chat(zip_path: Path, args) -> None:
    if getattr(args, "allow_other_chat", False) or zip_is_self_chat(zip_path):
        return
    raise ValueError(
        "这份导出里不止一个发送者，像是和别人的聊天，不是自己发给自己的投喂；为保护对方隐私不处理。"
        "请换成「自己发给自己」那份导出；确实要处理就加 --allow-other-chat。")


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
    files = [path for path in hits if path.is_file() and zip_is_self_chat(path)]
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
    """用模板生成完整执行卡。未提供的路径保留占位符，不编造本机目录。

    v1.5.2：执行卡不放 zip 路径；调用方给的 zip 只出现在 print-daily-prompt --json 的 zip_path。"""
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
    # v1.5.2：执行卡不再带 zip 路径——他先把 zip 路径单独发给 Agent，再粘贴执行卡。
    # zip_path / auto_zip 只用于 JSON 输出里的 zip_path 字段，不写进执行卡。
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
        .replace("{{VERSION}}", VERSION)
        .replace("\r\n", "\n")
    )

    filled_values = [value for value in (filled_skill, filled_root)
                     if value and not value.startswith("<")]
    slash_paths = bool(filled_values) and all("/" in value and "\\" not in value for value in filled_values)
    if slash_paths:
        text = text.replace("\\", "/")
    # v2.2.0：周日执行卡末尾追加周总结段（先查本机已有三记好，只列日期）；平日执行卡不变。
    if day_obj.weekday() == 6:
        weekly = load_sibling("weekly_summary")
        root_for_scan = Path(data_root).expanduser().resolve() if data_root else None
        block = weekly.sunday_card_block(weekly.scan_gratitude(day_obj, root_for_scan))
        if slash_paths:
            block = block.replace("\\", "/")
        text = text.rstrip() + "\n" + block
    return text.strip() + "\n"


def command_weekly_status(args: argparse.Namespace) -> int:
    root = root_path(args.root) if args.root else None
    day = parse_day(args.date, root)
    emit(load_sibling("weekly_summary").scan_gratitude(day, root, args.source))
    return 0


def command_validate_weekly(args: argparse.Namespace) -> int:
    root = root_path(args.root) if args.root else None
    day = parse_day(args.date, root)
    weekly = load_sibling("weekly_summary")
    if args.file:
        path = Path(args.file).expanduser().resolve()
    elif root:
        path = root / "weekly" / f"{weekly.iso_label(day)}.md"
    else:
        emit({"ok": False, "error": "请提供 --file 或 --root"})
        return 2
    result = weekly.validate_weekly(path, day)
    emit(result)
    return 0 if result["ok"] else 2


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


def _decode_text_bytes(raw: bytes) -> str:
    # 与 Path.read_text 一致，保留原有换行和内容去重哈希。
    for enc in ("utf-8-sig", "gb18030"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        text = raw.decode("utf-8", errors="replace")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def load_config(root: Path) -> dict:
    config_file = root / "config.json"
    if not config_file.exists():
        raise FileNotFoundError(f"找不到 {config_file}，请先执行 init。")
    parsed = json.loads(config_file.read_text(encoding="utf-8-sig"))
    if not isinstance(parsed, dict):
        raise ValueError(f"{config_file} 顶层必须是 JSON 对象。")
    return parsed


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
        for line in path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            if line.strip():
                try:
                    item = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(item, dict):
                    records.append(item)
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
# v1.5.0：微信导出的各类消息标记（WeChatBridge txt：「·发送者」行＋时间行＋体）。
CARD_MARK_RE = re.compile(
    r"^\[(?P<kind>链接|小程序|视频号|聊天记录|文件|视频|语音|动画表情|表情|位置|名片|音乐|直播|红包|转账|通话)\]\s*(?P<rest>.*?)\s*$")
STICKER_KINDS = {"动画表情", "表情"}
STICKER_ONLY_RE = re.compile(r"^(?:\[[^\[\]\s\d]{1,4}\]\s*)+$")  # 整行只有 [握手][玫瑰] 这类表情
ATTACHMENT_KINDS = {"文件", "视频"}
CARD_CARRIERS = {
    "链接": "链接（无网址）", "小程序": "小程序", "视频号": "视频号", "语音": "语音",
    "位置": "位置", "名片": "名片", "音乐": "音乐", "直播": "直播",
    "红包": "红包/转账", "转账": "红包/转账", "通话": "通话",
}
CHATREC_TOKEN = "\x01CHATREC"
FRONTMATTER_RE = re.compile(r"\A---\r?\n.*?\r?\n---\r?\n", re.DOTALL)
TEXT_SUFFIXES = {".md", ".txt"}


# v1.4.0：只能在 App 里打开的内页（如支付宝/蚂蚁财富小程序分享页）：网页端只有启动页占位图，
# 抓了也没有内容，单列「需人工（App内页）」，不算未读。
APP_PAGE_HOSTS = ("klv5qu.com", "render.alipay.com", "ds.alipay.com", "m.tb.cn")
# v1.5.0：只能在微信客户端里打开的页面（搜一搜/问一问跳转页）与需要登录才可见的页面。
WECHAT_INNER_HOSTS = ("search.weixin.qq.com",)
LOGIN_PAGE_HOSTS = ("wx.mail.qq.com", "mail.qq.com")


def _host(low: str) -> str:
    return re.sub(r"^https?://", "", low).split("/")[0].split("?")[0]


def _host_in(low: str, hosts) -> bool:
    host = _host(low)
    return any(host == h or host.endswith("." + h) for h in hosts)
APP_PAGE_PARAM_RE = re.compile(r"[?&](?:appid=\d+.*(?:startmultapp|appcleartop)|(?:startmultapp|appcleartop)=.*appid=\d+)")


def is_app_inner_page(low: str) -> bool:
    host = re.sub(r"^https?://", "", low).split("/")[0]
    return any(host == h or host.endswith("." + h) for h in APP_PAGE_HOSTS) or bool(APP_PAGE_PARAM_RE.search(low))


OTHER_VIDEO_HOSTS = ("youtube.com", "youtu.be", "douyin.com", "iesdouyin.com", "ixigua.com",
                     "kuaishou.com", "v.qq.com", "acfun.cn", "vimeo.com", "tiktok.com")


def classify_url(value: str) -> str:
    low = value.lower()
    if "mp.weixin.qq.com" in low:
        return "公众号图文/纯图" if "t=pages/image_detail" in low else "公众号文章"
    if is_app_inner_page(low):
        return "App内页"
    if "bilibili.com" in low or "b23.tv" in low:
        return "B站视频"
    if "channels.weixin.qq.com" in low or re.match(r"^https?://(?:www\.)?weixin\.qq\.com/sph/", low):
        return "视频号"
    if _host_in(low, WECHAT_INNER_HOSTS):
        return "微信内页"
    if _host_in(low, LOGIN_PAGE_HOSTS):
        return "需登录页"
    if _host_in(low, OTHER_VIDEO_HOSTS):
        return "其他视频"
    if "xiaohongshu.com" in low or "xhslink.com" in low:
        return "小红书"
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


def _collapse_chat_records(lines: list[str]) -> tuple[list[str], list[dict]]:
    """v1.5.0：「[聊天记录]」合并转发卡后面缩进的整段是别人的原话，收成一条，
    不拆成多条「随笔」（否则别人的话会被当成用户原文）。"""
    out: list[str] = []
    records: list[dict] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        match = CARD_MARK_RE.match(line.strip())
        if match and match.group("kind") == "聊天记录":
            nested: list[str] = []
            cursor = index + 1
            while cursor < len(lines):
                current = lines[cursor]
                if current.strip() and current[:1] in (" ", "\t", "\u3000"):
                    nested.append(current)
                    cursor += 1
                    continue
                if not current.strip():
                    ahead = cursor + 1
                    while ahead < len(lines) and not lines[ahead].strip():
                        ahead += 1
                    if ahead < len(lines) and lines[ahead][:1] in (" ", "\t", "\u3000") and nested is not None:
                        nested.append("")
                        cursor += 1
                        continue
                break
            body = "\n".join(part.strip() for part in nested)
            body = re.sub(r"\n{3,}", "\n\n", body).strip()
            records.append({"title": match.group("rest"), "text": body})
            out.append(line[: len(line) - len(line.lstrip())] + f"{CHATREC_TOKEN}{len(records) - 1}")
            index = cursor
            continue
        out.append(line)
        index += 1
    return out, records


def parse_messages(text: str, source_file: str) -> list[dict]:
    """把一份聊天文字记录拆成条目（不含 id）。

    规则：导出 frontmatter、标题行与引用行视为脚手架跳过；
    「**昵称** · 时间」头、独立时间行（含 昨天HH:MM）或整行裸 URL 开启一条新消息；
    其余行并入当前消息。消息内每个 URL 独立成条，[图片]/![[…]] 成贴图条，
    去掉 URL 与标记后仍有文字则另成一条随笔。混合消息因此拆为链接＋随笔。
    """
    text = FRONTMATTER_RE.sub("", text, count=1)
    lines, chat_records = _collapse_chat_records(text.splitlines())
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
        image_paths = list(dict.fromkeys(EMBED_RE.findall(body)))
        titles: dict[str, str] = {}
        forced: dict[str, str] = {}
        card_urls: list[str] = []
        cards: list[dict] = []
        kept: list[str] = []
        for line in body.splitlines():
            stripped = line.strip()
            if EMBED_RE.search(stripped):
                continue
            img = IMG_MARK_RE.match(stripped)
            if img:
                name = img.group("name")
                if not any(name in path for path in image_paths):
                    image_paths.append(f"附件/{name}")
                continue
            if stripped.startswith(CHATREC_TOKEN):
                record = chat_records[int(stripped[len(CHATREC_TOKEN):])]
                cards.append({
                    "type": "chat_record", "carrier": "合并转发聊天记录", "title": record["title"],
                    "text": record["text"], "message_time": mtime, "source_file": source_file,
                })
                continue
            card = CARD_MARK_RE.match(stripped)
            if card:
                kind, rest = card.group("kind"), card.group("rest")
                if kind in STICKER_KINDS:
                    continue
                found = URL_RE.search(rest)
                if found:
                    url = found.group(0)
                    titles[url] = rest.replace(url, "").strip()
                    if kind == "视频号":
                        forced[url] = "视频号"
                    card_urls.append(url)
                    continue
                if kind in ATTACHMENT_KINDS and rest:
                    image_paths.append(f"附件/{rest}")
                    continue
                cards.append({
                    "type": "card", "carrier": CARD_CARRIERS.get(kind, kind), "title": rest,
                    "card_kind": kind, "message_time": mtime, "source_file": source_file,
                })
                continue
            if STICKER_ONLY_RE.fullmatch(stripped):
                continue
            kept.append(line)
        cleaned = "\n".join(kept).strip()
        for path in image_paths:
            items.append({
                "type": "image", "carrier": classify_path(path), "title": "",
                "path": path, "message_time": mtime, "source_file": source_file,
            })
        urls = list(dict.fromkeys(card_urls + URL_RE.findall(cleaned)))
        items.extend(cards)
        if urls:
            for line in cleaned.splitlines():
                match = LINK_LINE_RE.match(line.strip())
                if match:
                    titles[match.group("url")] = match.group("title")
            for url in urls:
                items.append({
                    "type": "link", "carrier": forced.get(url) or classify_url(url), "title": titles.get(url, ""),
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
    ensure_self_chat(zip_path, args)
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
            raw = _decode_text_bytes(Path(entry["archived_path"]).read_bytes())
            origin = entry["archived_path"]
        else:
            raw = _decode_text_bytes(path.read_bytes())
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
        # v1.4.0：聊天里写的是「附件/图.jpg」、zip 里却在子目录时按文件名认作同一张，避免一图两条
        if Path(norm).name in {Path(ref).name for ref in referenced}:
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
    ensure_self_chat(zip_path, args)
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
NON_BODY_HEADING = "## 以下为非正文信息"

# 本地画像配置：只放使用者选定的数据目录，空白模板由 init/migrate-config 补建，
# 已存在绝不覆盖；真实填写内容绝不进公开仓库（仓库只允许虚构示例）。
COACH_PROFILE_RELATIVE = Path("profile") / "coach-profile.json"
COACH_PROFILE_FIELDS = (
    "schema_version", "role_context", "focus_areas", "priorities", "tone", "avoid", "notes",
)
# v1.6：主线优先级与「事实纠偏」（防归因错误）为可选字段，空模板里留空。
COACH_PROFILE_OPTIONAL_FIELDS = ("main_lines", "facts")
COACH_PROFILE_TEMPLATE = {
    "schema_version": 2,
    "role_context": "",
    "focus_areas": [],
    "priorities": [],
    "tone": "",
    "avoid": [],
    "notes": "",
    "main_lines": [],
    "facts": [],
}


def coach_profile_template_json() -> str:
    return json.dumps(COACH_PROFILE_TEMPLATE, ensure_ascii=False, indent=2) + "\n"


DAILY_PLACEHOLDER_MARK = "【待撰写】"
DAILY_PLACEHOLDER_BODY = (
    "【待撰写】v1.6 三层日报：先跑 notes-run 拿到逐篇笔记，再读 profile/coach-profile.json，"
    "把本段换成≤400字的结论；下面两层同样要写满。"
)
DAILY_PLACEHOLDER_LAYERS = (
    "## 今日收获\n\n【待撰写】8–15 条，每条：具体知识/判断/新信息＋「对你有什么用」一句＋末尾〔来源编号〕，合计≤1000字。\n\n"
    "## 分类档案\n\n" + "".join(f"### {c}\n\n【待撰写】\n\n" for c in ("课题", "点子", "新信息", "真知灼见", "时政热点", "技术突破"))
    + "### 读过但不留\n\n【待撰写】每条一句不留理由＋〔来源编号〕。"
)

EMPTY_DAY_MARK = "当天没有聊天记录，不做破万卷分析"


def is_empty_day_daily(text: str) -> bool:
    """识别空日占位日报：正文含固定声明，且不含【待撰写】。"""
    if not text or DAILY_PLACEHOLDER_MARK in text:
        return False
    body, _fmt = split_daily_body(text)
    return EMPTY_DAY_MARK in body


def empty_day_daily(day: date) -> str:
    """生成严格一日一档的空日日报正文（绝不合并多天）。"""
    mark = EMPTY_DAY_MARK
    return (
        f"# 破万卷日报 {day.isoformat()}\n\n"
        f"## 今日摘要\n\n{mark}\n\n"
        f"## 今日收获\n\n{mark}\n\n"
        f"## 分类档案\n\n{mark}\n"
    )


def write_empty_day_daily(root: Path, day: date, *, force: bool = False) -> dict:
    """写入 daily/<YYYY-MM-DD>.md 空日占位；已存在且非 force 时不覆盖。"""
    daily_dir = root / "daily"
    daily_dir.mkdir(parents=True, exist_ok=True)
    path = daily_dir / f"{day.isoformat()}.md"
    if path.exists() and not force:
        text = path.read_text(encoding="utf-8-sig")
        return {
            "ok": True,
            "empty_day": is_empty_day_daily(text) or EMPTY_DAY_MARK in text,
            "created": False,
            "daily": str(path),
            "date": day.isoformat(),
        }
    path.write_text(empty_day_daily(day), encoding="utf-8")
    return {
        "ok": True,
        "empty_day": True,
        "created": True,
        "daily": str(path),
        "date": day.isoformat(),
        "version": VERSION,
    }


def command_ensure_empty_day(args: argparse.Namespace) -> int:
    """无有效聊天记录的自然日：生成一日一档空日占位日报。"""
    root = root_path(args.root)
    day = parse_day(args.date, root)
    result = write_empty_day_daily(root, day, force=bool(getattr(args, "force", False)))
    emit(result)
    return 0 if result.get("ok") else 1



# 新格式正文禁用语句：命中即不合格（exit 2）。violations 只给规则名/提示/字符序号，
# 绝不回显匹配到的原文。旧格式（无「## 今日摘要」）不查禁用语句；非正文部分不检查。
FORBIDDEN_BODY_RULES = (
    ("count_phrase", re.compile(r"共\s*(?:有\s*)?[0-9一二三四五六七八九十百两]+\s*(?:条|篇|个)|今日共|新记录"),
     "正文不堆数量统计（共N条/篇/个、今日共、新记录式计数）；数量统计放分隔线之后的非正文小节。"),
    ("suggest_read", re.compile(r"建议(?:只|先)?(?:精读|细读|略读|二选一|必读)|二选一"),
     "正文不做新闻摘要式筛选指令（精读/略读/二选一类措辞）；给判断与长进。"),
    ("skippable", re.compile(r"可(?:以)?略过|无需处理|可(?:以)?跳过"),
     "正文不写「可略过/无需处理」式交代；没价值的内容直接不提。"),
    ("placeholder", re.compile(re.escape(DAILY_PLACEHOLDER_MARK)),
     "正文仍是无人值守占位草稿：须先 notes-run 拿到逐篇笔记、读本地画像，按 v1.6 三层写法撰写并过全部门控后才能交付。"),
)


# ---- v1.6.0：三层日报硬性验收（--strict / finish-daily 默认开启） ----
# 今日摘要（≤400字结论）/ 今日收获（8–15 条＋对你有什么用＋来源）/ 分类档案（六类＋读过但不留）。
# 第6轮「个人认知教练」规则（小动作、今天最值得带走的、正文禁清单、三行材料）已删除；
# 「小动作」「今天最值得带走」反而成了禁用写法。只给规则名/提示/字符序号，绝不回显原文。
STRICT_SUMMARY_RULES = (
    ("url_in_body", re.compile(r"https?://|www\.", re.IGNORECASE), "正文（摘要/收获）不放链接。"),
    ("path_in_body", re.compile(r"[A-Za-z]:\\|(?:^|[\s(（])/(?:home|Users|daily|memory|archive)/"), "正文不放本地路径。"),
    ("digest_phrase", re.compile(r"今日要闻|今日速览|新闻摘要|要闻速递|本期|盘点|要点如下|以下是|今天读了|今天转了|今天收藏了"),
     "今日摘要写结论，不写「今天读了/以下是」式流水账口吻。"),
)


def daily_v16():
    if "mod" not in _DAILY_V16:
        _DAILY_V16["mod"] = load_sibling("daily_v16")
    return _DAILY_V16["mod"]


def v2_candidates():
    if "v2_candidates" not in _DAILY_V16:
        _DAILY_V16["v2_candidates"] = load_sibling("v2_candidates")
    return _DAILY_V16["v2_candidates"]


def v2_attribution():
    if "v2_attribution" not in _DAILY_V16:
        _DAILY_V16["v2_attribution"] = load_sibling("v2_attribution")
    return _DAILY_V16["v2_attribution"]


def v2_judge():
    if "v2_judge" not in _DAILY_V16:
        _DAILY_V16["v2_judge"] = load_sibling("v2_judge")
    return _DAILY_V16["v2_judge"]


_DAILY_V16: dict = {}


def strict_body_violations(body: str, fmt: str, rest: str, profile: dict | None = None) -> list[dict]:
    """v1.6.0 硬性验收：三层结构＋字数/条数＋禁用写法＋反例回归（含画像驱动的归因校验）。"""
    dv = daily_v16()
    out: list[dict] = []
    if fmt != "new":
        out.append({"rule": "legacy_format", "position": 0,
                    "hint": "必须用 v1.6 三层格式：# 破万卷日报 <日期> → ## 今日摘要 → ## 今日收获 → ## 分类档案 → --- → 今日材料。"})
        out.extend(dv.counter_violations(body, profile))
        return out
    out.extend(dv.structure_violations(body))
    out.extend(dv.summary_insight_violations(body))
    layers = dv.parse_layers(body)
    front = layers.get(dv.LAYER_SUMMARY, "") + "\n" + layers.get(dv.LAYER_GAINS, "")
    for rule, pattern, hint in STRICT_SUMMARY_RULES:
        target = layers.get(dv.LAYER_SUMMARY, "") if rule == "digest_phrase" else front
        match = pattern.search(target)
        if match:
            out.append({"rule": rule, "hint": hint, "position": match.start()})
    out.extend(dv.counter_violations(body, profile))
    if not re.search(r"(?m)^\s*(?:\*\*|#+\s*)?今日材料", rest):
        out.append({"rule": "missing_materials", "position": 0,
                    "hint": "分隔线 --- 之后必须有脚本生成的「今日材料」小节。"})
    return out


def daily_gate_violations(root: Path, day: date, body: str) -> tuple[list[dict], dict]:
    """覆盖率门控＋阶段一笔记门控（需要数据目录里的抽取）。"""
    dv = daily_v16()
    extracts = load_day_extracts(root, day)
    report = dv.coverage_report(body, extracts, READ_OK_PREFIXES, pending_image_files)
    notes = dv.notes_status(root, day, extracts, READ_OK_PREFIXES, pending_image_files)
    violations = dv.coverage_violations(report) + dv.notes_violations(notes)
    return violations, {"coverage": report, "notes": notes}


def judge_file(root: Path, day: date) -> Path:
    return root / "state" / f"judge-{day.isoformat()}.json"


def judge_gate_violations(root: Path, day: date, body: str) -> list[dict]:
    """独立评审门控：按 (day, body_sha) 优先读取独立评审记录，兼容旧 state/judge-<day>.json。

    v2.1.1：禁用模型（如 DeepSeek）的通过记录不算数；评审模型必须在允许名单且与撰写模型不同。
    """
    dv = daily_v16()
    vc = v2_candidates()
    sha = dv.body_sha(body)
    record, path = vc.load_judge_record(root, day, sha)
    if path is None:
        return [{"rule": "judge_missing", "position": 0,
                 "hint": "还没有独立评审：跑 judge-run（或 judge-prompt → 另一个模型评审 → judge-record），通过后再 finish-daily。"}]
    if record is None:
        return [{"rule": "judge_missing", "position": 0, "hint": "评审记录损坏：重跑 judge-run。"}]
    if record.get("body_sha") != sha:
        return [{"rule": "judge_stale", "position": 0,
                 "hint": "评审针对的是改写前的正文：正文改过就要重跑 judge-run。"}]
    judge_model = normalize_doubao_model(record.get("judge_model"))
    writer_model = normalize_doubao_model(record.get("writer_model"))
    if judge_model not in ALLOWED_DOUBAO_MODELS:
        return [{"rule": "judge_model_forbidden", "position": 0,
                 "hint": (
                     f"评审模型「{judge_model or '（空）'}」不在允许名单，finish 不认这次通过。"
                     f"豆包只许 {', '.join(sorted(ALLOWED_DOUBAO_MODELS))}；"
                     f"撰写用 {DEFAULT_WRITER_MODEL}，独立评审用 {DEFAULT_JUDGE_MODEL}。请重跑 judge-run。"
                 ),
                 "judge_model": judge_model}]
    if not judge_model or judge_model.lower() == writer_model.lower():
        return [{"rule": "judge_not_independent", "position": 0,
                 "hint": (
                     f"独立评审要求评审模型与撰写模型不同（当前评审={judge_model or '（空）'}，"
                     f"撰写={writer_model or '（空）'}）。请用 --model {DEFAULT_JUDGE_MODEL} "
                     f"--writer-model {DEFAULT_WRITER_MODEL} 重跑 judge-run。"
                 )}]
    if not record.get("pass"):
        issues = record.get("issues") or []
        return [{"rule": "judge_failed", "position": 0,
                 "hint": "独立评审不通过，按问题清单改写后重跑 judge-run：" + "；".join(issues[:12]),
                 "issues": issues}]
    return []


def writing_brief(root: Path | None = None, kind: str = "daily") -> dict:
    """写法规则要点＋本地画像文件路径。不读取、不包含任何画像内容。"""
    profile_path = str(root / COACH_PROFILE_RELATIVE) if root else COACH_PROFILE_RELATIVE.as_posix()
    brief = {
        "positioning": "v1.6 三层日报：今日摘要（结论）→ 今日收获（最好的 8–15 条）→ 分类档案（尽量全，读过的每条都有交代）。",
        "profile_file": profile_path,
        "profile_policy": ("撰写前先读该本地画像文件（主线优先级 main_lines、事实纠偏 facts）；缺失或空白时按通用定位写并提示用户补全；"
                           "画像内容绝不进入本 JSON、对话复述或公开仓库。"),
        "forbidden": [
            "「小动作」（全面禁用）",
            "固定开头「今天最值得带走的……」",
            "揣测他的情绪或动机、与画像 facts 相反的归因",
            "逻辑断层/强行拔高（一件小事推出底气、人生）",
            "把认知重构写成损失框架（「哪个都不亏」→ 应为「选哪个都会赚」）",
            "刻意造作的练习（故意不买本来要买的东西）",
            "引用没读到的条目、编造内容",
            "【待撰写】占位未定稿",
        ],
        "non_body": "分隔线之后的「今日材料」由脚本按抽取状态生成并在 finish-daily 时重算，不要手改。",
        "standard_file": str(SKILL_DIR / "references" / "coach-writing-standard.md"),
        "gold_examples": [str(p) for p in sorted((SKILL_DIR / "references" / "gold").glob("gold-*.md"))],
        "finish_command": ("python scripts/powanjuan.py finish-daily --root <数据目录> --date <YYYY-MM-DD> "
                           "[--agent-seconds N]：结构/反例/覆盖率/笔记/独立评审五道门全过才弹结果窗。"),
    }
    if kind == "week":
        brief["rules"] = [
            "约1000字（目标900–1100），写这一周认知上的变化：修正或加深了哪个常见认知",
            "讲清与用户主线的关系：身心健康、亲密关系、解决难题（工作）、投资",
            "给一两个值得持续追的问题，不提前替用户回答",
            "一篇亲读推荐：说明为什么对用户此刻重要，不是内容摘要；没有合格者宁缺毋滥",
            "不堆标题、不堆数字；写人话，有真知灼见",
        ]
    else:
        brief["rules"] = [
            "①今日摘要 350–400 字左右，只写结论、不标内部编号；材料碰到他的主线时说清对他意味着什么；不写「行动：」句，不替他布置动作；他自己写下的计划只转述成他的决定",
            "②今日收获 8–15 条、合计≤1000字：每条＝具体知识/判断/新信息＋一句「对你有什么用」＋末尾〔来源编号〕",
            "③分类档案不限长度：课题/点子/新信息/真知灼见/时政热点/技术突破六类，每条带〔编号〕；读过但不留的放「### 读过但不留」，每条一句理由",
            "④每条读到全文的条目都要在②或③出现（覆盖率 100%）；没读到的不引用、不编造",
            "⑤只写材料里有的事实和他自己说过的话；不揣测情绪动机；归因以画像 facts 为准",
            "⑥正文提及视频、文章或摘录时，直接点出具体标题（如《……》），不要用「有个视频」「另一段视频摘录」等泛称。",
        ]
    return brief


def daily_body_status(root: Path, day: date) -> str:
    """日报正文状态：empty_day / placeholder（缺失/空白/含占位标记）/ final（已撰写）。"""
    path = root / "daily" / f"{day.isoformat()}.md"
    if not path.is_file():
        return "placeholder"
    try:
        text = path.read_text(encoding="utf-8-sig")
        body, _fmt = split_daily_body(text)
    except OSError:
        return "placeholder"
    if is_empty_day_daily(text):
        return "empty_day"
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
    if is_empty_day_daily(text):
        result = {
            "ok": True,
            "empty_day": True,
            "file": str(path),
            "format": "new",
            "v16_layers": True,
            "count_non_whitespace": len(EMPTY_DAY_MARK),
            "you_count": 0,
            "limit": getattr(args, "limit", DAILY_LIMIT),
            "floor": getattr(args, "floor", DAILY_FLOOR),
            "remaining": getattr(args, "limit", DAILY_LIMIT),
            "violations": [],
            "advisories": [],
            "gates": {
                "body": "passed",
                "images": "skipped",
                "coverage": "skipped",
                "notes": "skipped",
                "attribution": "skipped",
            },
            "strict": bool(getattr(args, "strict", False)),
            "is_candidate": False,
            "rule": ("v2.0.2：空日占位——当天没有聊天记录时仍生成一日一档日报，"
                     "正文写明「当天没有聊天记录，不做破万卷分析」；跳过笔记/看图/评审硬门。"),
        }
        emit(result)
        return 0
    body, fmt = split_daily_body(text)
    dv = daily_v16()
    vc = v2_candidates()
    ctx = vc.resolve_daily_context(
        path,
        root=getattr(args, "root", None),
        day_str=getattr(args, "date", None),
    )
    located = ctx["located"]
    v16 = fmt == "new" and dv.is_v16_body(body)
    # v2.0.1：只防极端、不卡微差——<300 或 >limit（默认450）硬拦截；350–400 偏好区间与「你」次数仅作轻量软提示。
    summary = dv.parse_layers(body)[dv.LAYER_SUMMARY] if fmt == "new" else body
    count = len(re.sub(r"\s+", "", summary))
    you_count = summary.count("你") if fmt == "new" else 0
    too_long = count > args.limit
    empty = fmt == "new" and count == 0
    floor = getattr(args, "floor", DAILY_FLOOR)
    hard_min = min(DAILY_HARD_MIN, floor) if floor > 0 else 0
    too_short = fmt == "new" and hard_min > 0 and 0 < count < hard_min
    violations: list[dict] = []
    advisories: list[dict] = []
    if too_short:
        violations.append({
            "rule": "summary_too_short",
            "hint": f"今日摘要仅 {count} 字，低于极端下限 {hard_min} 字（偏好区间 {DAILY_RECOMMENDED_MIN}–{DAILY_RECOMMENDED_MAX} 字左右）。",
            "position": 0,
        })
    elif fmt == "new" and floor > 0 and hard_min <= count < floor:
        advisories.append({
            "rule": "summary_below_recommended_floor",
            "hint": f"今日摘要 {count} 字（偏好区间 {DAILY_RECOMMENDED_MIN}–{DAILY_RECOMMENDED_MAX} 字左右）：仅作轻量提示，不硬拦截。",
            "position": 0,
        })
    if fmt == "new" and not too_long and count > DAILY_RECOMMENDED_MAX:
        advisories.append({
            "rule": "summary_above_recommended_range",
            "hint": f"今日摘要 {count} 字（偏好区间 {DAILY_RECOMMENDED_MIN}–{DAILY_RECOMMENDED_MAX} 字左右）：仅作轻量提示，未超极端上限 {args.limit} 字。",
            "position": 0,
        })
    if fmt == "new" and count > 0 and (you_count < 7 or you_count > 15):
        advisories.append({
            "rule": "summary_you_count_advisory",
            "hint": f"今日摘要里「你」出现 {you_count} 次（参考 7–15 次）：仅作对话感软提示，不作为硬门拦截。",
            "position": 0,
        })
    if fmt == "new":
        # 摘要与收获查禁用语句（分类档案允许出现标题等档案信息）；只报规则名/提示/字符序号。
        layers = dv.parse_layers(body)
        front = layers[dv.LAYER_SUMMARY] + "\n" + layers.get(dv.LAYER_GAINS, "")
        for rule, pattern, hint in FORBIDDEN_BODY_RULES:
            target = body if rule == "placeholder" else front
            match = pattern.search(target)
            if match:
                violations.append({"rule": rule, "hint": hint, "position": match.start()})
        advisories.extend(dv.v210_advisories(body))
    strict = bool(getattr(args, "strict", False))
    body_only = bool(getattr(args, "body_only", False))
    extra: dict = {}
    gates: dict[str, str] = {
        "body": "passed" if not (too_long or empty or violations) else "failed",
        "images": "skipped",
        "coverage": "skipped",
        "notes": "skipped",
        "attribution": "skipped",
    }
    if strict:
        profile_file = getattr(args, "profile", None)
        if profile_file:
            try:
                profile = json.loads(Path(profile_file).read_text(encoding="utf-8-sig"))
            except (OSError, ValueError):
                profile = {}
        else:
            profile = dv.load_profile(located[0]) if located else {}

        body_strict_v = strict_body_violations(body, fmt, daily_rest(text), profile)
        violations.extend(body_strict_v)
        gates["body"] = "passed" if not (too_long or empty or violations) else "failed"
        if profile:
            attr_v = dv.attribution_violations(body, profile)
            gates["attribution"] = "passed" if not attr_v else "failed"

        if ctx["error"] and not body_only:
            violations.append({
                "rule": "strict_context_missing",
                "hint": ctx["error"],
                "position": 0,
            })
            gates["images"] = "failed"
            gates["coverage"] = "failed"
            gates["notes"] = "failed"
            if not profile:
                gates["attribution"] = "failed"
        elif located and not body_only:
            img_v = image_view_violations(*located)
            violations.extend(img_v)
            gates["images"] = "passed" if not img_v else "failed"

            gate_v, extra = daily_gate_violations(located[0], located[1], body)
            cov_v = dv.coverage_violations(extra["coverage"])
            note_v = dv.notes_violations(extra["notes"])
            violations.extend(gate_v)
            gates["coverage"] = "passed" if not cov_v else "failed"
            gates["notes"] = "passed" if not note_v else "failed"
            if not profile:
                gates["attribution"] = "passed"
            advisories.extend(dv.check_mainline_artifact(located[0], located[1], body)["advisories"])
    ok = not (too_long or empty or violations)
    result = {
        "ok": ok,
        "file": str(path),
        "format": fmt,
        "v16_layers": v16,
        "count_non_whitespace": count,
        "you_count": you_count,
        "limit": args.limit,
        "floor": floor,
        "remaining": args.limit - count,
        "violations": violations,
        "advisories": advisories,
        "gates": gates,
        "strict": strict,
        "is_candidate": ctx["is_candidate"],
        "rule": ("v2.0.2：「## 今日摘要」偏好 350–400 字左右（仅极端 <300 或 >450 硬拦截，其余仅软提示 advisories）；"
                 "今日收获 8–15 条合计≤1000字、每条有「对你」与末尾〔来源〕；分类档案六类＋读过但不留；"
                 "--strict 严格门控（fail-closed：数据目录下候选稿或显式 --root/--date 定位不到抽取目录直接报错，"
                 "绝不静默跳过看图、覆盖率、逐篇笔记与归因四道门）。"),
    }
    if extra:
        result["coverage"] = extra.get("coverage")
        result["notes"] = {k: v for k, v in (extra.get("notes") or {}).items() if k != "dir"}
    if empty:
        result["error"] = "「## 今日摘要」为空：写≤400字结论；下面接今日收获与分类档案。"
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


# ---- v1.4.0：状态分类（单一信源）。脚本定标签，Agent 不改「今日材料」 ----
EXTRACT_SCHEMA = 2
STATUS_VERIFY_WALL = "需人工（验证墙）"
STATUS_APP_PAGE = "需人工（App内页）"
STATUS_CHANNELS = "需人工（视频号）"
STATUS_WECHAT_INNER = "需人工（微信内页）"
STATUS_LOGIN_PAGE = "需人工（需登录）"
STATUS_NO_URL = "需人工（导出无网址）"
STATUS_VOICE = "需人工（语音）"
STATUS_VIDEO_FILE = "需人工（视频文件）"
STATUS_VIDEO_SKIPPED = "视频未解析（默认模式）"
STATUS_EXCERPT = "已读节选"
FILE_TEXT_LIMIT = 30000  # 文件抽文字后进 extracts 的上限；全文另存 evidence/text.txt
VIDEO_FRAME_COUNT = 8
# 消息（没有可抓内容）→ 状态、原因、给用户的一句话
CARD_STATUS = {
    "链接（无网址）": (STATUS_NO_URL, "导出只带了标题、没带网址",
                    "微信导出里这条链接只有标题、没有网址，脚本读不到原文；列出来方便你在微信里看。"),
    "小程序": (STATUS_APP_PAGE, "小程序只能在微信里打开", "小程序消息网页端打不开，脚本读不到；列出来方便你在微信里看。"),
    "视频号": (STATUS_CHANNELS, "视频号只能在微信内打开", "视频号只能在微信里播放，脚本读不到；列出来方便你在微信里看。"),
    "语音": (STATUS_VOICE, "导出不含语音内容", "微信导出里没有这条语音的声音和文字，脚本读不到。"),
}
STATUS_IMAGE_PENDING = "待看图"
STATUS_IMAGE_VIEWED = "已看画面"
STATUS_DELETED = "内容已删除"
STATUS_DUPLICATE = "重复"
MANUAL_PREFIX = "需人工"
READ_OK_PREFIXES = ("全文已读", "用户原文", STATUS_IMAGE_VIEWED, STATUS_EXCERPT)
NOT_UNREAD_PREFIXES = READ_OK_PREFIXES + (STATUS_DUPLICATE, MANUAL_PREFIX, STATUS_DELETED, STATUS_VIDEO_SKIPPED)
SHORT_TEXT_CHARS = 200  # 正文少于此且有图：意思主要在图里，要逐张看


def strip_html_plain_text(raw: str) -> str:
    """剥离 HTML 标签与脚本/样式，返回纯文本（用于识别纯图 HTML 公众号文章）。"""
    if not raw:
        return ""
    cleaned = re.sub(r"(?is)<(script|style)\b[^>]*>.*?</\1>", " ", raw)
    cleaned = re.sub(r"(?s)<[^>]+>", " ", cleaned)
    cleaned = html.unescape(cleaned)
    return re.sub(r"\s+", "", cleaned)
MAX_IMAGES_PER_ITEM = 60
IMAGE_DESC_MIN = 4
IMAGE_DESC_PLACEHOLDER_RE = re.compile(r"^(?:未看|没看|略|无|图片|图|待看|todo|n/?a|-+|\.+)$", re.IGNORECASE)


def status_category(status: str) -> str:
    """把具体状态归到「今日材料」的计数类别。"""
    status = (status or "状态未知").strip()
    if status.startswith(MANUAL_PREFIX):
        return status.split("｜")[0]
    return status.split("（")[0].split("｜")[0].strip() or "状态未知"


def is_unread(entry: dict) -> bool:
    status = str(entry.get("status") or "").strip()
    if not status.startswith(NOT_UNREAD_PREFIXES):
        return True
    return bool(pending_image_files(entry))


def pending_image_files(entry: dict) -> list[str]:
    """该条还没记录看图描述的图片（each=逐张；batch=整组一条说明）。"""
    images = entry.get("images") or []
    if not images:
        return []
    mode = entry.get("image_review") or "each"
    if mode == "batch":
        return [] if str(entry.get("image_batch_note") or "").strip() else [Path(i["file"]).name for i in images]
    return [Path(i["file"]).name for i in images if not str(i.get("desc") or "").strip()]


def extract_path(root: Path, day: date, item_id: str) -> Path:
    clean_id = str(item_id or "").strip()
    if not clean_id or "/" in clean_id or "\\" in clean_id or ".." in clean_id:
        raise ValueError(f"非法条目 ID：{item_id!r}")
    base = (root / "memory" / "extracts" / day.isoformat()).resolve()
    target = (base / f"{clean_id}.json").resolve()
    if not target.is_relative_to(base):
        raise ValueError(f"条目 ID 越界：{item_id!r}")
    return target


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
    record["extract_schema"] = EXTRACT_SCHEMA
    for key in ("subtitle_level", "subtitle_lan", "subtitle_chars", "subtitle_source",
                "first_id", "error", "needs_action", "login_path",
                "images", "image_review", "image_batch_note", "images_failed", "images_skipped_small",
                "images_truncated", "contact_sheet", "needs_manual", "manual_reason", "page_status",
                "chksm_missing", "picture_page", "retryable", "wechat_cache", "asr_chars", "asr_model"):
        if key in payload:
            record[key] = payload[key]
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


WALL_LIMITS_PICTURE = ("纯图帖（小绿书）分享链接：微信只对微信客户端给内容，普通浏览器和脚本都只拿到「去验证」页"
                       "（脚本不绕过验证）。本机微信缓存里也没有这篇——你在电脑微信里点开过的，重跑时会自动补读。")
WALL_LIMITS_ARTICLE = ("微信对这条分享链接只给「去验证」页（只认微信环境，脚本不绕过验证）。"
                       "本机微信缓存里也没有这篇——你在电脑微信里点开过的，重跑时会自动补读。")


_VIDEO_TOOLS: dict = {}


def video_tools():
    """v1.5.1：本机视频工具（ffmpeg / yt-dlp / SenseVoice-Small）。测试可替换 _VIDEO_TOOLS["mod"]。"""
    if "mod" not in _VIDEO_TOOLS:
        _VIDEO_TOOLS["mod"] = load_sibling("video_tools")
    return _VIDEO_TOOLS["mod"]


def local_asr_func(config: dict, timeout: float):
    """本机有 yt-dlp + ffmpeg + SenseVoice 才返回转写函数，否则 None（降级链如实记「不可用」）。"""
    vt = video_tools()
    if not (vt.ytdlp_command(config) and vt.find_ffmpeg(config) and vt.asr_available(config)):
        return None
    return lambda url, out_dir: vt.asr_url(url, Path(out_dir) / "asr", config, timeout=max(600, timeout * 10))


def wechat_cache_enabled(config: dict) -> bool:
    """v1.5.1：默认在 Windows 上启用只读的本机微信缓存补读；config.wechat_cache=false 关闭。"""
    value = config.get("wechat_cache")
    if value is None:
        return os.name == "nt"
    return bool(value)


_WECHAT_CACHE = {}


def wechat_cache_article(url: str, fa, config: dict, loader=None):
    """验证墙兜底：在本机微信内置浏览器缓存里找同一篇（__biz/mid/idx/sn 相同），找到返回 (html, parsed, cache)。

    只读缓存文件：不改微信文件、不读聊天数据库、不解密、不联网、不用 cookie。"""
    try:
        cache = _WECHAT_CACHE.get("cache")
        if cache is None:
            module = loader() if loader else load_sibling("wechat_cache")
            dirs = config.get("wechat_cache_dirs")
            cache = module.WeChatCache([Path(d) for d in dirs] if dirs else None)
            _WECHAT_CACHE["cache"] = cache
        found = cache.article_html(url)
    except Exception:
        return None
    if not found:
        return None
    html, _cached_url = found
    parsed = fa.parse_article_html(html, url)
    if (parsed.get("page_status") or "ok") != "ok":
        return None
    if not (parsed.get("text") or "").strip() and not (parsed.get("content_images") or parsed.get("images")):
        return None
    return html, parsed, cache


def video_recheck(extract_file: Path, item: dict, video_parse: bool) -> bool:
    """v1.5.2：带 --video 重跑时，上次「视频未解析（默认模式）」的视频条目重新抽取（这次解析）。"""
    if not video_parse or not item_is_video(item):
        return False
    try:
        status = json.loads(extract_file.read_text(encoding="utf-8")).get("status", "")
    except (OSError, ValueError):
        return False
    return str(status).startswith(STATUS_VIDEO_SKIPPED)


def wall_recheck(extract_file: Path, config: dict) -> bool:
    """v1.5.1：上次是验证墙的条目，重跑时再查一次本机微信缓存（他可能刚在电脑微信里点开过）。"""
    if not wechat_cache_enabled(config):
        return False
    try:
        status = json.loads(extract_file.read_text(encoding="utf-8")).get("status", "")
    except (OSError, ValueError):
        return False
    return str(status).startswith(STATUS_VERIFY_WALL)


def cache_first_downloader(cache, network_download, config: dict | None = None, decoder=None):
    """图片先取本机微信缓存；缓存里是 wxgf（HEVC）就用本机 ffmpeg 解成 PNG；
    缓存里没有或解不开，再按原来的方式下载公开图片。"""
    def download(image_url, referer, timeout):
        data = None
        try:
            data = cache.image_bytes(image_url)
        except Exception:
            data = None
        if data and data[:4] == b"wxgf":
            if decoder is not None:
                data = decoder(data)
            else:
                module = load_sibling("wechat_cache")
                data = module.decode_wxgf(data, video_tools().find_ffmpeg(config or {}))
        return data if data else network_download(image_url, referer, timeout)
    return download


VIDEO_PARSE_KEY = "_video_parse"  # run-daily --video 时置 True，放在本次运行的 config 副本里（不写回 config.json）
SKIPPABLE_VIDEO_CARRIERS = {"B站视频", "其他视频"}


def video_parse_enabled(config: dict) -> bool:
    return bool(config.get(VIDEO_PARSE_KEY))


def item_is_video(item: dict, root: Path | None = None, day: date | None = None) -> bool:
    """视频条目：B站链接、其他公开视频链接、聊天里的视频文件（视频号本就只能在微信里看，另算需人工）。"""
    if item.get("type") == "link":
        url = item.get("url", "")
        carrier = classify_url(url) if url else item.get("carrier", "")
        return carrier in SKIPPABLE_VIDEO_CARRIERS
    if item.get("type") in ("image", "file"):
        return (Path(item.get("path", "")).suffix.lower() in VIDEO_FILE_SUFFIXES
                or item.get("carrier") == "视频文件")
    return False


def video_default_payload(item: dict, config: dict, bc=None) -> dict:
    """v1.5.2 默认模式：不解析视频，只登记标题等轻量信息，标「视频未解析（默认模式）」（不算未读）。"""
    url = item.get("url", "")
    title = item.get("title") or ""
    if not title and url and config.get("video", {}).get("default_mode_title", True):
        if classify_url(url) == "B站视频" and bc is not None:
            try:
                kind, value = bc.extract_video_id(url)
                view = bc.api_get(f"https://api.bilibili.com/x/web-interface/view?{kind}={value}",
                                  {}, 10, send_cookies=False)
                if view.get("code") == 0:
                    title = (view.get("data") or {}).get("title") or ""
            except Exception:
                title = ""
        else:
            command = video_tools().ytdlp_command(config)
            if command:
                try:
                    done = subprocess.run(command + ["--no-playlist", "--skip-download", "--no-cookies-from-browser",
                                                     "--print", "title", url], capture_output=True, timeout=20)
                    if done.returncode == 0:
                        title = done.stdout.decode("utf-8", errors="replace").strip().splitlines()[0] if done.stdout.strip() else ""
                except (subprocess.SubprocessError, OSError, IndexError):
                    title = ""
    label = title or url or Path(item.get("path", "")).name
    return {
        "status": STATUS_VIDEO_SKIPPED, "tool": "run-daily（默认不解析视频）",
        "title": title, "text": "",
        "evidence": [f"视频「{label}」；默认模式不解析（要解析：run-daily 加 --video，或对我说「解析视频」）"],
        "evidence_files": [],
        "limits": "默认模式不解析视频，只登记标题；不算未读。用户说「解析视频」时用 run-daily --video 补解析。",
    }


def extract_one_item(root: Path, day: date, item: dict, config: dict,
                     item_timeout: float, fa, bc) -> dict:
    """单条轻量抽取。任何异常向上抛，由 run-daily 隔离并记失败清单。"""
    kind = item.get("type")
    evidence_dir = root / "archive" / day.isoformat() / "evidence" / item["id"]
    if not video_parse_enabled(config) and item_is_video(item):
        if kind in ("image", "file") and resolve_attachment(root, day, item.get("path", "")) is None:
            pass  # 导出里没有原件：照常记「无法访问」
        else:
            return video_default_payload(item, config, bc)
    if kind == "chat_record":
        text = item.get("text", "")
        return {
            "status": "全文已读（合并转发聊天记录）" if text.strip() else STATUS_NO_URL,
            "tool": "run-daily（合并转发原样保留）", "text": text,
            "evidence": [f"合并转发「{item.get('title') or '聊天记录'}」；{len(text)} 字；这是别人的原话，不是用户自己的随笔"],
            "limits": "" if text.strip() else "导出里这条合并转发是空的，脚本读不到。",
            **({} if text.strip() else {"needs_manual": f"合并转发「{item.get('title') or '聊天记录'}」（{item.get('message_time') or '时间未知'}）"}),
        }
    if kind == "card":
        carrier = item.get("carrier", "")
        status, reason, hint = CARD_STATUS.get(
            carrier, (f"{MANUAL_PREFIX}（{carrier}）", f"{carrier}消息没有可读内容", f"{carrier}消息导出里没有内容，脚本读不到。"))
        label = item.get("title") or carrier
        return {
            "status": status, "tool": "run-daily（消息判定）", "text": "",
            "evidence": [f"[{item.get('card_kind') or carrier}] {label}"], "evidence_files": [],
            "needs_manual": f"「{label}」（{item.get('message_time') or '时间未知'} 的{carrier}，在微信聊天里找这条）",
            "manual_reason": reason, "limits": hint,
        }
    if kind == "note":
        return {
            "status": "用户原文", "tool": "run-daily（原样保留）",
            "text": item.get("text", ""),
            "evidence": [f"消息时间 {item.get('message_time') or '未知'}；来源 {item.get('source_file', '')}"],
            "limits": "",
        }
    if kind in ("image", "file"):
        rel = item.get("path", "")
        abs_path = resolve_attachment(root, day, rel)
        if item.get("carrier") == "贴图" or Path(rel).suffix.lower() in IMAGE_FILE_SUFFIXES:
            if abs_path is None:
                return {
                    "status": "无法访问", "tool": "run-daily（登记附件）", "text": "",
                    "evidence": [f"附件相对路径 {rel}"], "evidence_files": [],
                    "limits": "聊天里有图片标记，但导出 zip 里没有这张图（导出时未勾选附件或图片未下载）。",
                }
            return {
                "status": STATUS_IMAGE_PENDING, "tool": "run-daily（登记贴图，待宿主看图）",
                "text": "",
                "evidence": [f"附件相对路径 {rel}"],
                "evidence_files": [str(abs_path)],
                "images": [{"index": 1, "file": str(abs_path), "desc": ""}],
                "image_review": "each",
                "limits": "须宿主用看图能力逐张看并用 record-view 记下画面描述；finish-daily 未看全不通过。",
            }
        if abs_path is None:
            return {
                "status": "无法访问", "tool": "run-daily（登记附件）", "text": "",
                "evidence": [f"附件相对路径 {rel}"], "evidence_files": [],
                "limits": "聊天里有这个文件，但导出 zip 里没有原件（导出时未勾选附件或文件未下载）。",
            }
        if abs_path.suffix.lower() in VIDEO_FILE_SUFFIXES:
            return extract_video_file(abs_path, evidence_dir, rel, config)
        text, how = extract_file_text(abs_path)
        if text.strip():
            evidence_dir.mkdir(parents=True, exist_ok=True)
            (evidence_dir / "text.txt").write_text(text, encoding="utf-8")
            whole = len(text) <= FILE_TEXT_LIMIT
            return {
                "status": f"全文已读（{how}）" if whole else f"{STATUS_EXCERPT}（{how}，全文 {len(text)} 字，前 {FILE_TEXT_LIMIT} 字进抽取）",
                "tool": f"run-daily（{how}）", "text": text[:FILE_TEXT_LIMIT],
                "evidence": [f"附件 {abs_path.name}；抽出 {len(text)} 字；全文见 evidence/text.txt"],
                "evidence_files": [str(abs_path), str(evidence_dir / "text.txt")],
                "limits": "" if whole else f"文件很长，抽取只放前 {FILE_TEXT_LIMIT} 字；需要时读 evidence/text.txt。",
            }
        return {
            "status": "未读全文", "tool": "run-daily（登记附件）",
            "text": "",
            "evidence": [f"附件相对路径 {rel}"],
            "evidence_files": [str(abs_path)],
            "limits": "脚本抽不出这个文件的文字（扫描件/加密/不支持的格式）：宿主 Agent 打开原件读，或标明未读。",
        }
    if kind == "link":
        url = item.get("url", "")
        # v1.4.0：按当前规则重新判定载体（旧条目清单里的载体可能是旧规则判的）
        carrier = classify_url(url) if url else item.get("carrier", "")
        item["carrier"] = carrier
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
                asr_func=local_asr_func(config, item_timeout),
            )
            level = result.get("level", "none")
            if not result.get("ok"):
                asr = local_asr_func(config, item_timeout)
                got = asr(url, evidence_dir) if asr else {"ok": False}
                if not got.get("ok"):
                    raise RuntimeError(f"B站取数失败：{result.get('error')}")
                result.update(ok=True, level="asr", text_file=got["text_file"], chars=got.get("chars", 0),
                              subtitle_source="本机转写（yt-dlp 音频 + SenseVoice-Small）")
                level = "asr"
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
            limits = ("" if level not in ("none", "asr") else
                      "没有字幕，内容来自本机语音转写（SenseVoice-Small），专有名词可能有误；未看画面。" if level == "asr" else
                      "CC/AI/本机转写均不可得；未看画面。")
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
        if carrier == "其他视频":
            return extract_video_link(url, evidence_dir, config, item_timeout)
        if carrier == "视频号":
            return {
                "status": STATUS_CHANNELS, "tool": "run-daily（载体判定）",
                "text": "", "evidence": [url], "evidence_files": [],
                "needs_manual": url, "manual_reason": "视频号只能在微信内打开",
                "limits": "视频号链接只能在微信里播放，网页端拿不到视频（脚本不绕过）；列出来方便你在微信里看。",
            }
        if carrier in ("微信内页", "需登录页"):
            inner = carrier == "微信内页"
            return {
                "status": STATUS_WECHAT_INNER if inner else STATUS_LOGIN_PAGE, "tool": "run-daily（载体判定）",
                "text": "", "evidence": [url], "evidence_files": [],
                "needs_manual": url,
                "manual_reason": "微信搜一搜/问一问页只能在微信里打开" if inner else "需要登录才能看",
                "limits": ("这是微信「搜一搜/问一问」页，只能在微信里打开，脚本读不到；列出来方便你在微信里看。" if inner
                           else "这个页面要登录才能看（脚本不使用你的登录凭据），脚本读不到；列出来方便你自己看。"),
            }
        if carrier == "App内页":
            return {
                "status": STATUS_APP_PAGE, "tool": "run-daily（载体判定）",
                "text": "", "evidence": [url], "evidence_files": [],
                "needs_manual": url, "manual_reason": "App 内页，网页端只有启动页占位",
                "limits": "App 内页（小程序/金融 App 分享页）网页端只有启动页，脚本读不到；列出来方便你在对应 App 里看。",
            }
        html = fa.fetch_html(url, timeout=int(item_timeout))
        parsed = fa.parse_article_html(html, url)
        page = parsed.get("page_status") or "ok"
        cache_used = None
        if page == "verify_wall" and wechat_cache_enabled(config):
            cached = wechat_cache_article(url, fa, config)
            if cached is not None:
                html, parsed, cache_used = cached
                page = parsed.get("page_status") or "ok"
        evidence_dir.mkdir(parents=True, exist_ok=True)
        (evidence_dir / "raw.html").write_text(html, encoding="utf-8")
        (evidence_dir / "text.txt").write_text(parsed["title"] + "\n\n" + parsed["text"], encoding="utf-8")
        (evidence_dir / "images.json").write_text(json.dumps(parsed["images"], ensure_ascii=False, indent=2), encoding="utf-8")
        base = {
            "tool": ("fetch_article.py + wechat_cache.py（本机微信缓存，只读）" if cache_used else "fetch_article.py（标准库）"),
            "title": parsed["title"] or item.get("title", ""),
            "page_status": page,
            "evidence_files": [str(evidence_dir / "raw.html"), str(evidence_dir / "text.txt")],
        }
        if cache_used:
            base["wechat_cache"] = True
        if page == "verify_wall":
            missing = "mp.weixin.qq.com" in url.lower() and "chksm=" not in url
            picture_link = "t=pages/image_detail" in url.lower()
            return {**base,
                    "status": STATUS_VERIFY_WALL, "text": "",
                    "evidence": ["微信返回「环境异常/去验证」页：0 字 0 图（未绕过验证）"],
                    "needs_manual": url, "chksm_missing": missing,
                    "retryable": not missing,
                    "manual_reason": ("纯图帖分享链接没带签名，微信要求验证" if picture_link else
                                      "链接缺 chksm 签名，微信要求验证" if missing else "微信要求验证（可能是访问过快）"),
                    "limits": WALL_LIMITS_PICTURE if picture_link else WALL_LIMITS_ARTICLE}
        if page == "deleted":
            return {**base, "status": STATUS_DELETED, "text": "",
                    "evidence": ["页面提示内容已删除/违规不可见"],
                    "limits": "原文已被删除或不可见，无人能读到；不算未读。"}
        text = parsed["text"].strip()
        plain_text = strip_html_plain_text(text)
        plain_text_len = len(plain_text)
        image_urls = parsed.get("content_images") or parsed.get("images") or []
        downloaded = {"files": [], "failed": [], "skipped_small": 0, "truncated": 0}
        downloader = getattr(fa, "download_images", None)
        if image_urls and downloader is not None:
            extra = {}
            if cache_used is not None and getattr(fa, "download_image", None) is not None:
                extra["downloader"] = cache_first_downloader(cache_used, fa.download_image, config)
            downloaded = downloader(image_urls, evidence_dir / "images", url,
                                    max_images=int(config.get("max_images_per_item", MAX_IMAGES_PER_ITEM)),
                                    workers=int(config.get("image_workers", 6)),
                                    timeout=min(30, max(5, int(item_timeout / 3))), **extra)
        files = downloaded["files"]
        images = [{"index": f["index"], "file": f["file"], "url": f["url"], "desc": ""} for f in files]
        pure_image_html = bool(image_urls) and plain_text_len < PURE_IMAGE_HTML_CHARS
        image_first = (
            carrier in IMAGE_TEXT_CARRIERS
            or parsed.get("picture_page")
            or plain_text_len < SHORT_TEXT_CHARS
            or pure_image_html
        )
        payload = {**base, "text": parsed["text"], "images": images,
                   "images_failed": len(downloaded["failed"]),
                   "images_skipped_small": downloaded["skipped_small"],
                   "images_truncated": downloaded["truncated"],
                   "picture_page": bool(parsed.get("picture_page")) or pure_image_html,
                   "evidence": [f"正文 {plain_text_len} 字；图 {len(image_urls)} 张，已下载 {len(files)} 张"
                                f"（失败 {len(downloaded['failed'])}，过小跳过 {downloaded['skipped_small']}）；raw.html 已归档"]}
        if files:
            payload["image_review"] = "each" if image_first else "batch"
            sheet_maker = getattr(fa, "make_contact_sheet", None)
            if sheet_maker is not None and len(files) > 1:
                sheet = sheet_maker([f["file"] for f in files], evidence_dir / "images" / "contact-sheet.jpg")
                if sheet:
                    payload["contact_sheet"] = sheet
        if image_first and files:
            payload["status"] = STATUS_IMAGE_PENDING
            payload["limits"] = "意思主要在图里：须逐张看图并用 record-view 记画面描述（图里有字要抄出来）。"
        elif plain_text:
            payload["status"] = "全文已读（本机微信缓存）" if cache_used is not None else "全文已读"
            payload["limits"] = ("" if not files else
                                 "正文已读；配图已下载，须看一遍并用 record-view --batch 记一句整组画面说明。")
        else:
            payload["status"] = "仅摘要"
            failed_note = f"图片 {len(downloaded['failed'])} 张下载失败；" if downloaded["failed"] else ""
            payload["limits"] = f"页面无可抽正文且无可下载的图（{failed_note}可能登录墙/动态渲染）。"
        if cache_used is not None:
            payload["evidence"][0] = "本机微信缓存补读（只读，未绕过验证）；" + payload["evidence"][0]
            if downloaded["failed"]:
                payload["limits"] = (payload.get("limits", "") + f" 另有 {len(downloaded['failed'])} 张图本机缓存里没有、网上也下不到，未看到。").strip()
        return payload
    return {"status": "未读全文", "text": "", "limits": f"未知条目类型 {kind}"}


IMAGE_FILE_SUFFIXES = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".heic"}


VIDEO_FILE_SUFFIXES = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi"}


def extract_file_text(path: Path) -> tuple[str, str]:
    """v1.5.0：把文件里的文字抽出来（标准库优先，可选 pypdf / pdftotext）。抽不出返回 ("", "")。"""
    suffix = path.suffix.lower()
    try:
        if suffix in {".txt", ".md", ".csv", ".json", ".srt", ".vtt"}:
            raw = path.read_bytes()
            for enc in ("utf-8-sig", "gb18030"):
                try:
                    return raw.decode(enc), "文本文件"
                except UnicodeDecodeError:
                    continue
            return raw.decode("utf-8", errors="replace"), "文本文件"
        if suffix in {".epub", ".docx"}:
            import zipfile
            from html import unescape
            parts = []
            with zipfile.ZipFile(path) as zf:
                names = sorted(n for n in zf.namelist()
                               if (suffix == ".epub" and n.lower().endswith((".xhtml", ".html", ".htm")))
                               or (suffix == ".docx" and n == "word/document.xml"))
                for name in names:
                    markup = zf.read(name).decode("utf-8", errors="replace")
                    markup = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", "", markup)
                    markup = re.sub(r"(?i)</(p|div|h\d|li|w:p)>|<br\s*/?>", "\n", markup)
                    parts.append(unescape(re.sub(r"<[^>]+>", "", markup)))
            text = re.sub(r"\n\s*\n+", "\n\n", "\n".join(parts)).strip()
            return text, "EPUB 文本" if suffix == ".epub" else "Word 文本"
        if suffix == ".pdf":
            try:
                from pypdf import PdfReader  # type: ignore
                reader = PdfReader(str(path))
                text = "\n".join((page.extract_text() or "") for page in reader.pages).strip()
                if text:
                    return text, "PDF 文本"
            except Exception:
                pass
            tool = shutil.which("pdftotext")
            if tool:
                done = subprocess.run([tool, "-layout", str(path), "-"], capture_output=True, timeout=120)
                text = done.stdout.decode("utf-8", errors="replace").strip()
                if text:
                    return text, "PDF 文本"
    except Exception:
        return "", ""
    return "", ""


def extract_video_file(path: Path, evidence_dir: Path, rel: str, config: dict | None = None) -> dict:
    """本地视频文件 → ffmpeg 均匀抽帧（给宿主/豆包看图）＋ 音频本机转写（SenseVoice-Small）。

    v1.5.1：工具按 config.video → PATH → winget 用户级位置查找；缺 ffmpeg 才单列需人工。"""
    config = config or {}
    vt = video_tools()
    frames = vt.extract_frames(path, evidence_dir / "images", VIDEO_FRAME_COUNT, config) if vt.find_ffmpeg(config) else []
    if not frames:
        return {
            "status": STATUS_VIDEO_FILE, "tool": "run-daily（登记视频文件）", "text": "",
            "evidence": [f"附件 {path.name}"], "evidence_files": [str(path)],
            "needs_manual": str(path), "manual_reason": "本机没有 ffmpeg，抽不了画面",
            "limits": "视频文件已归档，但本机没有 ffmpeg，抽不了画面也转不了声音：装好 ffmpeg 后重跑即可。",
        }
    return _video_payload(vt, path, evidence_dir, frames, config, f"附件 {path.name}", [str(path)])


def _video_payload(vt, media: Path, evidence_dir: Path, frames: list, config: dict,
                   label: str, files: list[str]) -> dict:
    asr = vt.asr_media(media, evidence_dir, config) if vt.asr_available(config) else {"ok": False, "error": "本机没有 SenseVoice-Small"}
    text = Path(asr["text_file"]).read_text(encoding="utf-8") if asr.get("ok") else ""
    heard = (f"声音已本机转写 {asr.get('chars', 0)} 字（SenseVoice-Small）" if text
             else f"声音未转写（{asr.get('error') or '不可用'}）")
    payload = {
        "status": "全文已读（本地转写）" if text else STATUS_IMAGE_PENDING,
        "tool": "run-daily（ffmpeg 抽帧" + (" + SenseVoice 转写" if text else "") + "，待宿主看图）",
        "text": text,
        "evidence": [f"{label}；均匀抽 {len(frames)} 帧；{heard}"],
        "evidence_files": files + [str(f) for f in frames] + ([asr["text_file"]] if text else []),
        "images": [{"index": i, "file": str(f), "desc": ""} for i, f in enumerate(frames, start=1)],
        "image_review": "each",
        "limits": ("逐字稿是机器转写，专有名词可能有误；抽帧须宿主逐帧看并 record-view 记描述。" if text else
                   "只看了抽出的画面帧，没听到声音；须宿主逐帧看并 record-view 记描述。"),
    }
    if text:
        payload["asr_chars"] = asr.get("chars", 0)
        payload["asr_model"] = asr.get("model")
    return payload


def extract_video_link(url: str, evidence_dir: Path, config: dict, item_timeout: float) -> dict:
    """其他公开视频链接（YouTube/抖音/西瓜等）→ yt-dlp 下 720p 以内视频 → 抽帧 + 本机转写。不带 cookie。"""
    vt = video_tools()
    got = vt.download_media(url, evidence_dir / "media", audio_only=False, config=config,
                            timeout=max(600, item_timeout * 10))
    if not got.get("ok"):
        return {
            "status": "未读声音/未读全文（视频下载失败）", "tool": "video_tools.py（yt-dlp）", "text": "",
            "evidence": [url], "evidence_files": [],
            "limits": f"{got.get('error') or 'yt-dlp 不可用'}；没看到画面也没听到声音。",
        }
    media = Path(got["file"])
    frames = vt.extract_frames(media, evidence_dir / "images", VIDEO_FRAME_COUNT, config)
    payload = _video_payload(vt, media, evidence_dir, frames, config, f"yt-dlp 下载 {media.name}", [])
    if not config.get("video", {}).get("keep_media"):
        try:
            media.unlink()
        except OSError:
            pass
    if not frames:
        payload.pop("images", None)
        payload.pop("image_review", None)
        if not payload["text"]:
            payload["status"] = "未读声音/未读全文（视频处理失败）"
    return payload


def resolve_attachment(root: Path, day: date, rel: str) -> Path | None:
    """附件在解压目录里的真实位置：先按相对路径，再按文件名在解压目录里找（导出常把图放子目录）。"""
    base = root / "inbox" / day.isoformat() / "解压"
    direct = base / rel
    if direct.is_file():
        return direct
    name = Path(rel).name
    if name and base.is_dir():
        for candidate in base.rglob(name):
            if candidate.is_file():
                return candidate
    return None


def auto_daily_draft(root: Path, day: date, extracts: list[dict], stats: dict,
                     paths: dict | None = None) -> str:
    """无人值守时的诚实日摘草稿（第6轮：正文＝占位，材料入非正文）。

    脚本不替 Agent 写判断：正文是一行【待撰写】占位（validate-daily 的 placeholder
    规则判为不合格，保证未定稿不会被当成最终日报）。非正文只写三行「今日材料」：
    今日计数、未读条目与原因、明细位置。逐条标题、一句话要点、亲读建议、来源 URL、
    路径清单一律不写——同样的信息已在 memory/extracts/ 与 archive/ 里，重复输出只是浪费。
    Agent 须先读 profile/coach-profile.json 与 memory/extracts/ 下全部抽取，按
    v1.6 三层写法（今日摘要／今日收获／分类档案）撰写、过全部门控后交付。
    """

    return (
        f"# 破万卷日报 {day.isoformat()}\n\n## 今日摘要\n\n{DAILY_PLACEHOLDER_BODY}\n\n{DAILY_PLACEHOLDER_LAYERS}\n\n---\n\n"
        + materials_section(day, extracts, draft=True)
    )


def _short_id(entry: dict) -> str:
    return re.sub(r"^\d{8}-", "", str(entry.get("id", "?")))


def materials_section(day: date, extracts: list[dict], draft: bool = False) -> str:
    """「今日材料」由脚本按抽取状态生成（v1.4.0 单一信源）：Agent 不手写标签，
    run-daily / record-view / finish-daily 每次都按 memory/extracts 重算覆盖。

    - 计数按状态类别；
    - 未读只算真正没读到的（含还没看的图）；
    - 需人工（验证墙/App内页/视频号）、重复、内容已删除不算未读，单列；需人工附链接，方便他自己看。
    """
    extracts = sorted(extracts, key=lambda e: str(e.get("id", "")))
    counts: dict[str, int] = {}
    unread: dict[str, list[str]] = {}
    manual: list[dict] = []
    duplicates: list[str] = []
    deleted: list[str] = []
    for entry in extracts:
        status = str(entry.get("status") or "状态未知").strip()
        pending = pending_image_files(entry)
        key = STATUS_IMAGE_PENDING if (pending and status.startswith(READ_OK_PREFIXES)) else status_category(status)
        counts[key] = counts.get(key, 0) + 1
        sid = _short_id(entry)
        if status.startswith(MANUAL_PREFIX):
            manual.append(entry)
        elif status.startswith(STATUS_VIDEO_SKIPPED):
            pass  # v1.5.2：默认不解析的视频单列在「不算未读」
        elif status.startswith(STATUS_DUPLICATE):
            first = str(entry.get("first_id") or "")
            if first and first.startswith(day.strftime("%Y%m%d")):
                duplicates.append(f"{sid}（同 {_short_id({'id': first})}）")
            elif re.match(r"^\d{8}-\d{3}$", first):
                duplicates.append(f"{sid}（同 {first[4:6]}-{first[6:8]} 的 {first[9:]}）")
            else:
                duplicates.append(sid)
        elif status.startswith(STATUS_DELETED):
            deleted.append(sid)
        elif is_unread(entry):
            if pending:
                unread.setdefault("还没看图", []).append(f"{sid}·{len(pending)}张")
                continue
            raw = str(entry.get("needs_action") or entry.get("limits") or status).strip()
            reason = re.split(r"[（(：:，,；;。\n]", raw)[0].strip()[:24] or status
            unread.setdefault(reason, []).append(sid)
    count_line = "、".join(f"{k} {v}" for k, v in counts.items()) or "无条目"
    unread_line = "；".join(f"{'/'.join(ids)}（{why}）" for why, ids in unread.items()) or "无"
    lines = [
        f"{NON_BODY_HEADING}\n",
        "**今日材料**",
        f"- 今日 {len(extracts)} 条：{count_line}。",
        f"- 未读：{unread_line}。",
    ]
    others = []
    skipped_videos = [_short_id(e) for e in extracts if str(e.get("status", "")).startswith(STATUS_VIDEO_SKIPPED)]
    if skipped_videos:
        others.append("视频未解析（默认模式） " + "/".join(skipped_videos))
    if duplicates:
        others.append("重复 " + "、".join(duplicates))
    if deleted:
        others.append("原文已删除 " + "/".join(deleted))
    if manual:
        groups: dict[str, list[str]] = {}
        for entry in manual:
            groups.setdefault(str(entry.get("status")).replace(MANUAL_PREFIX, "").strip("（）"), []).append(_short_id(entry))
        others.append("只能在微信或 App 里看 " + "；".join(f"{k} {'/'.join(v)}" for k, v in groups.items()))
    if others:
        lines.append(f"- 不算未读：{'；'.join(others)}。")
    if manual:
        lines.append("- 脚本读不到的链接（只认微信/对应 App；你在电脑微信里点开过的公众号文章，重跑时会自动从本机微信缓存补读）：")
        for entry in manual:
            link = str(entry.get("needs_manual") or entry.get("source") or "")
            lines.append(f"  - {_short_id(entry)} {link}")
    lines.append(f"- 逐条抽取见 memory/extracts/{day.isoformat()}/；原始聊天与证据（含已下载图片）见 inbox/ 与 archive/。")
    text = "\n".join(lines) + "\n"
    if draft:
        text += ("\n本草稿由 run-daily 自动生成：正文为占位，须由 Agent 先逐张看完待看图（record-view 记描述），"
                 f"再读 profile/coach-profile.json 与 memory/extracts/{day.isoformat()}/ 全部抽取，撰写正文并通过 finish-daily 后才交付。"
                 "「今日材料」由脚本按抽取状态生成，不要手改。\n")
    return text


def load_day_extracts(root: Path, day: date) -> list[dict]:
    out = []
    for path in sorted((root / "memory" / "extracts" / day.isoformat()).glob("*.json")):
        try:
            item = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(item, dict):
            out.append(item)
    return out


def refresh_daily_materials(root: Path, day: date, final: bool = False) -> bool:
    """按最新抽取重写日报的非正文（正文原样保留）。返回是否改动。旧格式/无非正文标题不动。"""
    path = root / "daily" / f"{day.isoformat()}.md"
    if not path.is_file():
        return False
    text = path.read_text(encoding="utf-8-sig")
    index = text.find(NON_BODY_HEADING)
    if index < 0:
        return False
    body_status = "placeholder" if DAILY_PLACEHOLDER_MARK in text[:index] else "final"
    draft = not final and body_status == "placeholder"
    updated = text[:index] + materials_section(day, load_day_extracts(root, day), draft=draft)
    if updated != text:
        path.write_text(updated, encoding="utf-8")
        return True
    return False


def command_run_daily(args: argparse.Namespace) -> int:
    root = root_path(args.root)
    config = dict(load_config(root))
    video_parse = bool(getattr(args, "video", False))
    config[VIDEO_PARSE_KEY] = video_parse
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
    now_iso = datetime.now(timezone.utc).isoformat()
    if not run_state.get("started_at"):
        run_state["started_at"] = now_iso
    run_state["last_started_at"] = now_iso
    run_state["budget_seconds"] = budget
    logger.log(f"run-daily 开始 date={day.isoformat()} budget={budget:.0f}s item_timeout={item_timeout:.0f}s 第{run_state['runs']}次运行"
               f" 视频模式={'解析' if video_parse else '默认不解析'}")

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
            allow_other_chat=getattr(args, "allow_other_chat", False),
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
        # v2.0.2：无有效聊天记录 → 自动空日占位（严格一日一档），不算失败。
        logger.log("步骤② 无条目：按空日占位生成日报（当天没有聊天记录，不做破万卷分析）。")
        empty = write_empty_day_daily(root, day)
        daily_file = Path(empty["daily"])
        emit({
            "ok": True,
            "empty_day": True,
            "version": VERSION,
            "date": day.isoformat(),
            "daily": str(daily_file),
            "daily_created": bool(empty.get("created")),
            "items_total": 0,
            "log": str(logger.path),
            "message": EMPTY_DAY_MARK,
        })
        logger.close()
        return 0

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

    # ④ 逐条抽取：已完成跳过（幂等/续跑），单条失败隔离，预算用尽即停。
    # v1.4.0：网页/公众号并行抓取（fetch_workers，默认 4），B站与附件串行；验证墙且带签名的条目
    # 视为可重试（多半是访问过快），本轮末尾串行补抓一次，重跑也会再试。
    processed = skipped_done = failed = pending = 0
    force = bool(getattr(args, "force", False))
    lock = threading.Lock()
    todo_ids: list[str] = []
    for item_id in process_ids:
        item = by_id.get(item_id)
        if item is None:
            continue
        target = extract_path(root, day, item_id)
        prior = run_state["items"].get(item_id, {})
        if target.exists() and not force and prior.get("status") not in ("failed", "retry") \
                and not wall_recheck(target, config) and not video_recheck(target, item, video_parse):
            skipped_done += 1
            run_state["items"][item_id] = {"status": "done", "seconds": prior.get("seconds", 0), "resumed": True}
            continue
        todo_ids.append(item_id)

    def run_one(item_id: str, retry_round: bool = False) -> None:
        nonlocal processed, failed, pending
        item = by_id[item_id]
        if time.monotonic() - started > budget:
            with lock:
                pending += 1
                run_state["items"][item_id] = {"status": "pending"}
            return
        item_started = time.monotonic()
        try:
            payload = extract_one_item(root, day, item, config, item_timeout, fa, bc)
            write_extract(root, day, item, payload)
            seconds = round(time.monotonic() - item_started, 2)
            with lock:
                state = "retry" if payload.get("retryable") else "done"
                run_state["items"][item_id] = {"status": state, "seconds": seconds}
                if not retry_round:
                    processed += 1
                extra = f" level={payload['subtitle_level']} lan={payload.get('subtitle_lan')}" if "subtitle_level" in payload else ""
                imgs = f" 图{len(payload.get('images') or [])}" if payload.get("images") else ""
                logger.log(f"{item_id} {item.get('type')} {item.get('carrier', '')} → {payload['status']}{extra}{imgs} {seconds}s"
                           + ("（重试轮）" if retry_round else ""))
        except Exception as exc:  # 单条失败隔离：不影响其余条目
            seconds = round(time.monotonic() - item_started, 2)
            error = f"{type(exc).__name__}: {exc}"
            write_extract(root, day, item, {
                "status": "无法访问", "tool": "run-daily", "text": "",
                "error": error, "evidence": [item.get("url") or item.get("path") or ""],
                "limits": "单条失败已隔离；重跑 run-daily 会重试本条。",
            })
            with lock:
                run_state["items"][item_id] = {"status": "failed", "seconds": seconds, "error": error}
                if not retry_round:
                    failed += 1
                logger.log(f"{item_id} {item.get('type')} {item.get('carrier', '')} → 失败（已隔离）：{error} {seconds}s")
        with lock:
            save_state()

    def parallel_ok(item_id: str) -> bool:
        item = by_id[item_id]
        return item.get("type") == "link" and item.get("carrier") != "B站视频"

    web_ids = [i for i in todo_ids if parallel_ok(i)]
    serial_ids = [i for i in todo_ids if not parallel_ok(i)]
    workers = max(1, int(getattr(args, "workers", None) or config.get("fetch_workers", 4)))
    if web_ids:
        with ThreadPoolExecutor(max_workers=min(workers, len(web_ids))) as pool:
            list(pool.map(run_one, web_ids))
    for item_id in serial_ids:
        run_one(item_id)
    retry_ids = [i for i in todo_ids if run_state["items"].get(i, {}).get("status") in ("retry", "failed")
                 and parallel_ok(i)]
    if retry_ids and time.monotonic() - started < budget:
        logger.log(f"重试轮：{len(retry_ids)} 条（验证墙但带签名/网络失败），串行慢速再抓一次。")
        for item_id in retry_ids:
            time.sleep(float(config.get("retry_delay_seconds", 2)))
            before = run_state["items"].get(item_id, {}).get("status")
            run_one(item_id, retry_round=True)
            after = run_state["items"].get(item_id, {}).get("status")
            if before == "failed" and after != "failed":
                failed -= 1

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
    elif refresh_daily_materials(root, day):
        logger.log("日报已存在：正文原样保留，「今日材料」按最新抽取状态重算。")
    image_pending = {e["id"]: pending_image_files(e) for e in extracts_today if pending_image_files(e)}
    manual_items = [{"id": e["id"], "status": e.get("status"), "link": e.get("needs_manual")}
                    for e in extracts_today if str(e.get("status", "")).startswith(MANUAL_PREFIX)]
    if image_pending:
        logger.log(f"待看图：{len(image_pending)} 条共 {sum(len(v) for v in image_pending.values())} 张；"
                   "宿主须逐张看并 record-view 记描述（pending-views 可列清单），否则 finish-daily 不通过。")
    code, validation = call_captured(command_validate_daily, file=str(daily_file), limit=DAILY_LIMIT)
    body_status = daily_body_status(root, day)
    if body_status == "placeholder":
        logger.log("日摘正文为占位草稿（draft_is_placeholder=true）：须由 Agent 先读 profile/coach-profile.json，"
                   "先 notes-run 逐篇笔记，再按 v1.6 三层写法撰写，通过 validate-daily --strict 与 judge-run 后交付。")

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
        "image_pending_items": len(image_pending),
        "image_pending_count": sum(len(v) for v in image_pending.values()),
        "manual_items": manual_items,
        "next_images": (f"python scripts/powanjuan.py pending-views --root \"{root}\" --date {day.isoformat()}"
                        if image_pending else None),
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
ARTICLE_CARRIERS = {"公众号文章", "知乎", "网页链接", "个人网页", "课程主页", "App内页"}
IMAGE_TEXT_CARRIERS = {"公众号图文/纯图", "其他图文"}
VIDEO_CARRIERS = {"B站视频", "视频号", "视频文件", "其他视频"}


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
        elif kind in ("note", "chat_record"):
            counts["notes"] += 1

    elapsed = None
    recorded_e2e = None
    run_state_file = root / "state" / f"run-{day.isoformat()}.json"
    if run_state_file.exists():
        try:
            rs = json.loads(run_state_file.read_text(encoding="utf-8"))
            elapsed = rs.get("last_elapsed_seconds")
            recorded_e2e = rs.get("elapsed_seconds")
        except (OSError, json.JSONDecodeError):
            pass
    agent_secs = getattr(args, "agent_seconds", None)
    if agent_secs is None and recorded_e2e is not None:
        agent_secs = float(recorded_e2e)

    day_extracts = load_day_extracts(root, day)
    read_status = {
        "unread": sum(1 for e in day_extracts
                      if is_unread(e) and not str(e.get("status", "")).startswith((MANUAL_PREFIX, STATUS_DUPLICATE, STATUS_DELETED))),
        "manual": sum(1 for e in day_extracts if str(e.get("status", "")).startswith(MANUAL_PREFIX)),
        "images_viewed": sum(
            len(e.get("images") or []) if (e.get("image_review") == "batch" and str(e.get("image_batch_note") or "").strip())
            else sum(1 for i in (e.get("images") or []) if str(i.get("desc") or "").strip())
            for e in day_extracts),
        "images_pending": sum(len(pending_image_files(e)) for e in day_extracts),
    }
    summary_file = root / "state" / f"summary-{day.isoformat()}.json"
    summary = {
        **read_status,
        "ok": True, "version": VERSION, "date": day.isoformat(),
        "elapsed_pipeline_seconds": elapsed,
        "agent_seconds": agent_secs,
        "elapsed_seconds": agent_secs,
        "elapsed_human": format_duration(agent_secs) if agent_secs is not None else None,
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
    total = max(0, int(round(float(seconds))))
    minutes, rest = divmod(total, 60)
    return f"{minutes} 分 {rest} 秒" if minutes else f"{rest} 秒"


def compute_end_to_end_elapsed(root: Path, day: date, now: datetime | None = None) -> tuple[float | None, str | None, str]:
    """从 state/run-<日期>.json 的 started_at 到当前时刻计算端到端耗时。"""
    now_dt = now or datetime.now(timezone.utc)
    finished_iso = now_dt.isoformat()
    run_state_file = root / "state" / f"run-{day.isoformat()}.json"
    if not run_state_file.exists():
        return None, None, finished_iso
    try:
        rs = json.loads(run_state_file.read_text(encoding="utf-8"))
        raw_start = rs.get("started_at")
        if not raw_start:
            return None, None, finished_iso
        started_dt = datetime.fromisoformat(str(raw_start))
        if started_dt.tzinfo is None:
            started_dt = started_dt.replace(tzinfo=timezone.utc)
        elapsed = max(0.0, round((now_dt - started_dt).total_seconds(), 1))
        return elapsed, format_duration(elapsed), finished_iso
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return None, None, finished_iso


def record_finish_timing(root: Path, day: date, elapsed_seconds: float | None, finished_iso: str) -> dict:
    """把端到端完成时间与耗时写回 state/run-<日期>.json（保留已有字段）。"""
    run_state_file = root / "state" / f"run-{day.isoformat()}.json"
    rs: dict = {"date": day.isoformat(), "items": {}, "runs": 0}
    if run_state_file.exists():
        try:
            rs = json.loads(run_state_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass
    elapsed_human = format_duration(elapsed_seconds) if elapsed_seconds is not None else None
    rs["finished_at"] = finished_iso
    rs["updated_at"] = finished_iso
    if elapsed_seconds is not None:
        rs["elapsed_seconds"] = round(float(elapsed_seconds), 1)
        rs["elapsed_human"] = elapsed_human
    run_state_file.parent.mkdir(parents=True, exist_ok=True)
    run_state_file.write_text(json.dumps(rs, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return rs


def _spawn_windows_popup(engine: Path, script: Path, extra_args: list[str]) -> subprocess.Popen:
    """拉起独立 WinForms 弹窗进程：关闭标准流管道并尝试脱离调用方 Job Object，避免 Shell 退出时弹窗被顺带回收。"""
    cmd = [str(engine), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), *extra_args]
    base_flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    breakaway = getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0x01000000)
    popen_kwargs = dict(
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
    )
    try:
        return subprocess.Popen(cmd, creationflags=base_flags | breakaway, **popen_kwargs)
    except OSError:
        return subprocess.Popen(cmd, creationflags=base_flags, **popen_kwargs)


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
    """与 show-result.ps1 的 Get-ResultMessage 同一份文案。v1.7：第 1 行端到端耗时，第 2 行分析资料总量与分项，其余每项一行。"""
    lines = []
    agent = summary.get("agent_seconds") if summary.get("agent_seconds") is not None else summary.get("elapsed_seconds")
    lines.append(f"端到端耗时：{format_duration(agent)}" if agent is not None else "端到端耗时：未记录")
    lines.append(
        f"分析资料 {summary.get('messages_new', 0)} 条：文章 {summary.get('articles', 0)} 篇｜"
        f"图文 {summary.get('image_text', 0)} 条｜视频 {summary.get('videos', 0)} 个｜"
        f"你给自己的随笔 {summary.get('notes', 0)} 条｜贴图 {summary.get('images', 0)} 张"
    )
    if summary.get("range_start") and summary.get("range_end"):
        lines.append(f"时间范围：{summary['range_start']} 至 {summary['range_end']}")
    else:
        lines.append("时间范围：本次无新增消息（全部重复或无时间范围）")
    lines.append(f"去重跳过 {summary.get('messages_dup', 0)} 条")
    if "unread" in summary:
        lines.append(f"未读 {summary.get('unread', 0)} 条")
        lines.append(f"只能在微信或 App 里看的 {summary.get('manual', 0)} 条（链接在日报末尾）")
        lines.append(f"已看图 {summary.get('images_viewed', 0)} 张")
    if summary.get("body_status") == "placeholder":
        lines.append("正文待 Agent 撰写")
    shown = display_daily_path(summary, root=root)
    if shown:
        lines.append(f"日报：{shown}")
    lines.append("")
    lines.append("请选择：查看今日日报（默认）／打开所在文件夹并复制路径／今天先不看")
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
            # v2.0.1：关闭父进程 stdin/stdout/stderr 管道 + CREATE_NO_WINDOW + 尝试 CREATE_BREAKAWAY_FROM_JOB，
            # 避免 Agent/Shell 工具在命令结束时因管道未关或 Job 回收而顺带杀掉 WinForms 弹窗。
            proc = _spawn_windows_popup(engine, script, ["-SummaryPath", summary_path])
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
            _spawn_windows_popup(engine, script, ["-FailPath", str(fail_path)])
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


def command_pending_views(args: argparse.Namespace) -> int:
    root = root_path(args.root)
    day = parse_day(args.date, root)
    rows = []
    for entry in load_day_extracts(root, day):
        pending = pending_image_files(entry)
        if not pending:
            continue
        files = {Path(i["file"]).name: i["file"] for i in entry.get("images") or []}
        rows.append({
            "id": entry["id"], "status": entry.get("status"), "carrier": entry.get("carrier"),
            "mode": entry.get("image_review") or "each",
            "contact_sheet": entry.get("contact_sheet"),
            "pending": [files.get(name, name) for name in pending],
        })
    emit({"ok": True, "date": day.isoformat(), "items": len(rows),
          "images": sum(len(r["pending"]) for r in rows), "pending": rows,
          "how": ("mode=each：逐张用看图能力看（可先看 contact_sheet 总览再打开单张），图里有字要抄出来；"
                  "mode=batch（正文已读的长文配图）：看完 contact_sheet 总览页（或逐张）后记一句整组说明；"
                  "mode=each 用 record-view --id <ID> --file <文件名> --desc \"…\"；mode=batch 用 --batch --desc 记一句整组说明；"
                  "多条可写进 JSON 用 record-view --json 一次记。没看的不要写。")})
    return 0


def _apply_view(root: Path, day: date, item_id: str, file_ref: str | None, batch: bool, desc: str) -> dict:
    desc = (desc or "").strip()
    if len(re.sub(r"\s+", "", desc)) < IMAGE_DESC_MIN or IMAGE_DESC_PLACEHOLDER_RE.match(desc):
        raise ValueError(f"{item_id}：描述太短或是占位（至少 {IMAGE_DESC_MIN} 个字，写看到了什么）。")
    path = extract_path(root, day, item_id)
    if not path.is_file():
        raise ValueError(f"找不到条目抽取：{item_id}")
    entry = json.loads(path.read_text(encoding="utf-8"))
    images = entry.get("images") or []
    if not images:
        raise ValueError(f"{item_id} 没有已下载的图片可记录。")
    if batch:
        entry["image_batch_note"] = desc
        if (entry.get("image_review") or "each") == "each" and len(images) > 1:
            raise ValueError(f"{item_id} 要求逐张看图（mode=each）：请用 --file 逐张记录。")
        if len(images) == 1:
            images[0]["desc"] = desc
    else:
        if not file_ref:
            raise ValueError("缺 --file（或用 --batch）。")
        ref = str(file_ref).strip()
        hit = None
        for image in images:
            name = Path(image["file"]).name
            if ref == name or ref == Path(name).stem or (ref.isdigit() and int(ref) == int(image.get("index", -1))):
                hit = image
                break
        if hit is None:
            raise ValueError(f"{item_id} 里没有图片 {ref}。")
        hit["desc"] = desc
    entry["images"] = images
    if not pending_image_files(entry) and str(entry.get("status", "")).startswith(STATUS_IMAGE_PENDING):
        entry["status"] = STATUS_IMAGE_VIEWED
        entry["limits"] = ""
    entry["viewed_at"] = datetime.now(timezone.utc).isoformat()
    path.write_text(json.dumps(entry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"id": item_id, "status": entry["status"], "pending": len(pending_image_files(entry))}


def command_record_view(args: argparse.Namespace) -> int:
    root = root_path(args.root)
    day = parse_day(args.date, root)
    requests = []
    if getattr(args, "json_file", None):
        data = json.loads(Path(args.json_file).expanduser().read_text(encoding="utf-8-sig"))
        if isinstance(data, dict):
            data = [data]
        for row in data:
            requests.append((str(row.get("id") or args.id or ""), row.get("file"), bool(row.get("batch")), str(row.get("desc") or "")))
    else:
        requests.append((str(args.id or ""), getattr(args, "file", None), bool(getattr(args, "batch", False)), str(args.desc or "")))
    results, errors = [], []
    for item_id, file_ref, batch, desc in requests:
        if item_id and not re.match(r"^\d{8}-\d{3}$", item_id):
            item_id = f"{day.strftime('%Y%m%d')}-{int(item_id):03d}" if item_id.isdigit() else item_id
        try:
            results.append(_apply_view(root, day, item_id, file_ref, batch, desc))
        except (ValueError, OSError, json.JSONDecodeError) as exc:
            errors.append({"id": item_id, "file": file_ref, "error": str(exc)})
    refresh_daily_materials(root, day)
    remaining = sum(len(pending_image_files(e)) for e in load_day_extracts(root, day))
    emit({"ok": not errors, "recorded": len(results), "results": results, "errors": errors,
          "remaining_images": remaining})
    return 0 if not errors else 2


def image_view_violations(root: Path, day: date) -> list[dict]:
    pending = [(e["id"], len(pending_image_files(e))) for e in load_day_extracts(root, day) if pending_image_files(e)]
    if not pending:
        return []
    ids = "、".join(f"{_short_id({'id': i})}（{n} 张）" for i, n in pending[:30])
    return [{"rule": "image_unviewed", "position": 0,
             "hint": (f"还有 {sum(n for _, n in pending)} 张图没记录看图描述：{ids}。先跑 pending-views，"
                      "逐张看图后用 record-view 记下画面（图里的字要抄），再重跑 finish-daily。")}]


def daily_file_root_day(path: Path) -> tuple[Path, date] | None:
    """daily/<YYYY-MM-DD>[...].md → (数据根, 日期)；支持正式版与同日重写候选稿。"""
    return v2_candidates().resolve_daily_context(path)["located"]


def command_finish_daily(args: argparse.Namespace) -> int:
    """每天收尾唯一入口：先硬性验收（--strict + 独立评审），通过后再重算「今日材料」并出结果摘要/弹窗。
    支持 --file 验收候选稿（如 2026-12-13-重写版.md），候选稿通过后绝不自动覆盖正式版，需显式 promote-daily。
    验收不通过：退出码 2，绝不改动原文件。"""
    root = root_path(args.root)
    explicit_file = getattr(args, "file", None)
    if explicit_file:
        daily_file = Path(explicit_file).expanduser().resolve()
        inferred_day = v2_candidates().parse_day_from_filename(daily_file)
        day = parse_day(args.date, root) if args.date else (inferred_day or parse_day(None, root))
    else:
        day = parse_day(args.date, root)
        daily_file = (root / "daily" / f"{day.isoformat()}.md").resolve()
    official_file = (root / "daily" / f"{day.isoformat()}.md").resolve()
    is_candidate = daily_file != official_file
    give_up = bool(getattr(args, "give_up", False))
    no_popup = bool(getattr(args, "no_popup", False))
    # v2.1.3：当天正式日报必须弹出「今日结果」窗；误传 --no-popup 时忽略它。
    # 补跑历史日期、候选稿仍可用 --no-popup 静默收尾。
    no_popup_ignored = no_popup and not is_candidate and day == parse_day(None, root)
    if no_popup_ignored:
        no_popup = False

    def _reject(payload: dict, violations=None, error: str | None = None) -> int:
        if give_up:
            message = fail_message(day, daily_file, violations, error=error)
            payload["popup"] = ({"method": "none", "shown": False, "title": FAIL_POPUP_TITLE, "message": message}
                                if no_popup else show_fail_popup(message))
            if no_popup_ignored:
                payload["popup"]["no_popup_ignored"] = True
                payload["popup"]["no_popup_ignored_reason"] = "当天正式日报必须弹出「今日结果」窗，已忽略 --no-popup"
        emit(payload)
        return 2

    if not daily_file.is_file():
        return _reject({"ok": False, "stage": "validate",
                        "error": f"日报不存在：{daily_file}；先 run-daily 再撰写正文。"},
                       error=f"日报不存在：{daily_file}；先 run-daily 再撰写正文。")

    # v2.0.0：先校验（只读），通过后再写归档/刷新「今日材料」，绝不在门控失败时改写原文件。
    daily_text = daily_file.read_text(encoding="utf-8-sig")
    if is_empty_day_daily(daily_text):
        emit({
            "ok": True,
            "empty_day": True,
            "version": VERSION,
            "date": day.isoformat(),
            "daily": str(daily_file),
            "message": EMPTY_DAY_MARK,
            "deliver": "空日占位已就位：对话里只告知日期与路径，不贴日报原文。",
            **weekly_after_daily(root, day),
        })
        return 0
    code, validation = call_captured(
        command_validate_daily,
        file=str(daily_file),
        limit=args.limit,
        strict=True,
        root=str(root),
        date=day.isoformat(),
    )
    if code != 0:
        return _reject({"ok": False, "stage": "validate", "version": VERSION, "daily": str(daily_file),
                        "violations": validation.get("violations", []),
                        "advisories": validation.get("advisories", []),
                        "gates": validation.get("gates"),
                        "count_non_whitespace": validation.get("count_non_whitespace"),
                        "next": "按 violations 的提示改写正文（对照 references/gold/ 与 coach-writing-standard.md），再重跑 finish-daily；通过前不得交付。"},
                       violations=validation.get("violations", []))
    judge_violations = judge_gate_violations(root, day, split_daily_body(daily_text)[0])
    if judge_violations:
        return _reject({"ok": False, "stage": "judge", "version": VERSION, "daily": str(daily_file),
                        "violations": judge_violations,
                        "next": "先过独立评审：judge-run（与撰写不同的模型），按 issues 改写后重跑，通过后再 finish-daily。"},
                       violations=judge_violations)

    if is_candidate:
        emit({
            "ok": True,
            "version": VERSION,
            "date": day.isoformat(),
            "daily": str(daily_file),
            "is_candidate": True,
            "gates": validation.get("gates"),
            "advisories": validation.get("advisories", []),
            "next": (
                f"候选稿验收通过（原正式版未改动）。如需升级为 {day.isoformat()} 正式版并自动备份原正式版，运行："
                f"python scripts/powanjuan.py promote-daily --root {root} --date {day.isoformat()} --file {daily_file}"
            ),
        })
        return 0

    # 正式版门控全过后，再重算分隔线后的「今日材料」（不动正文，不破坏 body_sha）
    refresh_daily_materials(root, day, final=True)
    auto_elapsed, auto_human, finished_iso = compute_end_to_end_elapsed(root, day)
    explicit_agent = getattr(args, "agent_seconds", None)
    resolved_elapsed = float(explicit_agent) if explicit_agent is not None else auto_elapsed
    elapsed_human = format_duration(resolved_elapsed) if resolved_elapsed is not None else auto_human
    record_finish_timing(root, day, resolved_elapsed, finished_iso)
    _, summary = call_captured(command_daily_summary, root=str(root), date=day.isoformat(),
                               agent_seconds=resolved_elapsed, archive_dir=getattr(args, "archive_dir", None))
    popup = {"method": "none", "shown": False, "message": result_message(summary)} if no_popup \
        else show_result_popup(summary, summary["summary_path"])
    if no_popup_ignored:
        popup["no_popup_ignored"] = True
        popup["no_popup_ignored_reason"] = "当天正式日报必须弹出「今日结果」窗，已忽略 --no-popup"
    emit({"ok": True, "version": VERSION, "date": day.isoformat(), "daily": str(daily_file),
          "count_non_whitespace": validation.get("count_non_whitespace"),
          "elapsed_seconds": resolved_elapsed,
          "elapsed_human": elapsed_human,
          "summary_path": summary["summary_path"], "popup": popup,
          "deliver": "对话里只简短告知完成情况和日报路径，不贴「今日摘要」「今日收获」原文（他自己打开 MD 看）；popup.method=stdout 时把 popup.message 一并贴出。",
          **weekly_after_daily(root, day)})
    return 0


def weekly_after_daily(root: Path, day: date) -> dict:
    """v2.2.0：平日交付日报后结束；周日交付日报后继续写当周周总结。"""
    if day.weekday() != 6:
        return {"after_daily": "end"}
    weekly = load_sibling("weekly_summary")
    scan = weekly.scan_gratitude(day, root)
    return {
        "after_daily": "weekly-summary",
        "weekly": {
            "label": scan["label"],
            "weekly_path": scan["weekly_path"],
            "gratitude_collected": scan["collected"],
            "gratitude_missing": scan["missing"],
            "next": (f"周日：日报已交付，继续写周总结 {scan['weekly_path']}（SKILL.md「每周亲读 / 周日周总结」），"
                     f"写完运行 python scripts/powanjuan.py validate-weekly --root {root} --date {day.isoformat()}"),
        },
    }


# ---- v1.6.0：两阶段流水线（逐篇笔记 → 三层撰写）＋独立评审 ----

# 派活脚本路径只放本机 config.json 的 v16.dispatch（或环境变量 PWJ_DOUBAO_DISPATCH），仓库里不写任何本机路径。
DOUBAO_DISPATCH_DEFAULT = ""
def command_promote_daily(args: argparse.Namespace) -> int:
    """v2.0.0：将已通过 --strict 与独立评审的候选稿显式升级为当天正式版，升级前自动备份原正式版进 daily/archive/。"""
    root = root_path(args.root)
    candidate_file = Path(args.file).expanduser().resolve()
    inferred_day = v2_candidates().parse_day_from_filename(candidate_file)
    day = parse_day(args.date, root) if args.date else (inferred_day or parse_day(None, root))
    if not candidate_file.is_file():
        emit({"ok": False, "stage": "validate", "error": f"候选稿不存在：{candidate_file}"})
        return 2

    code, validation = call_captured(
        command_validate_daily,
        file=str(candidate_file),
        limit=args.limit,
        strict=True,
        root=str(root),
        date=day.isoformat(),
    )
    if code != 0:
        emit({"ok": False, "stage": "validate", "version": VERSION, "daily": str(candidate_file),
              "violations": validation.get("violations", []),
              "gates": validation.get("gates"),
              "error": "候选稿未通过 --strict 校验，禁止 promote 升级为正式版。"})
        return 2

    body, _ = split_daily_body(candidate_file.read_text(encoding="utf-8-sig"))
    judge_violations = judge_gate_violations(root, day, body)
    if judge_violations:
        emit({"ok": False, "stage": "judge", "version": VERSION, "daily": str(candidate_file),
              "violations": judge_violations,
              "error": "候选稿未通过独立评审（judge），禁止 promote 升级为正式版。"})
        return 2

    sha = daily_v16().body_sha(body)
    promoted = v2_candidates().promote_daily_candidate(root, day, candidate_file, sha)
    refresh_daily_materials(root, day, final=True)
    emit({"ok": True, "version": VERSION, "date": day.isoformat(), **promoted})
    return 0


# v2.1.1：豆包 CLI 只允许这两个模型；默认撰写 MiniMax M4 高速，独立评审换模型时用 Kimi K3.1 Pro 高速。
ALLOWED_DOUBAO_MODELS = frozenset({"MiniMax M4 高速", "Kimi K3.1 Pro 高速"})
DEFAULT_WRITER_MODEL = "MiniMax M4 高速"
DEFAULT_JUDGE_MODEL = "Kimi K3.1 Pro 高速"


def normalize_doubao_model(name: str | None) -> str:
    return (name or "").strip()


def assert_allowed_doubao_model(name: str, *, role: str = "model") -> str:
    """名单外的模型名直接拒绝，避免交接单再指定 DeepSeek 等。"""
    model = normalize_doubao_model(name)
    if not model:
        raise ValueError(f"{role} 不能为空：豆包只允许 {', '.join(sorted(ALLOWED_DOUBAO_MODELS))}。")
    if model not in ALLOWED_DOUBAO_MODELS:
        raise ValueError(
            f"{role}「{model}」不在允许名单。豆包 CLI 只许：{', '.join(sorted(ALLOWED_DOUBAO_MODELS))}；"
            f"默认撰写用 {DEFAULT_WRITER_MODEL}，独立评审换模型时用 {DEFAULT_JUDGE_MODEL}。禁止 DeepSeek。"
        )
    return model


JUDGE_DEFAULTS = {"dispatch": DOUBAO_DISPATCH_DEFAULT, "model": "", "writer_model": "", "effort": "max",
                  "timeout_sec": 1800, "notes_workers": 5}


def v16_settings(root: Path) -> dict:
    config = load_config(root)
    merged = dict(JUDGE_DEFAULTS)
    merged.update({k: v for k, v in (config.get("v16") or {}).items() if v not in (None, "")})
    return merged


def parse_dispatch_stdout(raw: bytes) -> dict:
    """派活脚本最后一行 JSON。Windows PowerShell 5.1 的控制台编码可能是 GBK：先试 UTF-8，
    路径不存在再试 GBK，取能落到真实目录的那个。"""
    best: dict = {}
    for encoding in ("utf-8", "gbk", "mbcs"):
        try:
            text = raw.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
        for line in reversed(text.splitlines()):
            line = line.strip()
            if line.startswith("{") and line.endswith("}"):
                try:
                    info = json.loads(line)
                except ValueError:
                    continue
                if not best:
                    best = info
                if info.get("workdir") and Path(info["workdir"]).is_dir():
                    return info
                break
    return best


def doubao_dispatch(settings: dict, project: str, task: str, prompt: str, model: str | None = None,
                    runner=None) -> dict:
    """调用本机豆包工作 CLI 派活脚本；返回 {ok, workdir, result_md, text, raw}。
    遥测报错时 ok 可能为 false 但活已干完：以 workdir/result.md 实际产出为准。
    v2.1.1：显式传入的 model 必须在 ALLOWED_DOUBAO_MODELS 内。"""
    script = str(settings.get("dispatch") or os.environ.get("PWJ_DOUBAO_DISPATCH") or DOUBAO_DISPATCH_DEFAULT)
    if not script and runner is None:
        return {"ok": False, "workdir": None, "result_md": None, "text": "", "exit_code": None,
                "error": "没配置豆包派活脚本：在 <数据目录>\\config.json 的 v16.dispatch 写本机 _doubao-dispatch.ps1 路径。"}
    cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script,
           "-Project", project, "-Task", task, "-TimeoutSec", str(int(settings.get("timeout_sec") or 1800)),
           "-Prompt", prompt]
    if model:
        try:
            model = assert_allowed_doubao_model(model, role="豆包模型")
        except ValueError as exc:
            return {"ok": False, "workdir": None, "result_md": None, "text": "", "exit_code": None,
                    "error": str(exc)}
        cmd += ["-Model", model]
        if settings.get("effort"):
            cmd += ["-Effort", str(settings["effort"])]
    if settings.get("dispatch_root"):
        cmd += ["-Root", str(settings["dispatch_root"])]
    if runner is not None:
        return runner(cmd)
    completed = subprocess.run(cmd, capture_output=True, timeout=int(settings.get("timeout_sec") or 1800) + 300)
    info = parse_dispatch_stdout(completed.stdout or b"")
    text = ""
    result_md = info.get("result_md")
    if result_md and Path(result_md).is_file():
        text = Path(result_md).read_text(encoding="utf-8-sig", errors="replace")
    return {"ok": bool(info.get("ok")), "workdir": info.get("workdir"), "result_md": result_md,
            "text": text or str(info.get("text") or ""), "exit_code": completed.returncode}


def command_notes_plan(args: argparse.Namespace) -> int:
    dv = daily_v16()
    root = root_path(args.root)
    day = parse_day(args.date, root)
    settings = v16_settings(root)
    workers = int(args.workers or settings.get("notes_workers") or 5)
    extracts = load_day_extracts(root, day)
    host_only: list[str] = []
    if getattr(args, "exclude_user_notes", False):
        # 他自己写给自己的随笔可以不派给外部会话，由宿主自己写笔记（notes-collect --from 宿主目录）。
        host_only = [e["id"] for e in extracts if str(e.get("status") or "").startswith("用户原文")]
        extracts = [e for e in extracts if e["id"] not in host_only]
    batches = dv.plan_note_batches(extracts, workers, READ_OK_PREFIXES, pending_image_files)
    folder = root / "state" / f"notes-{day.isoformat()}"
    folder.mkdir(parents=True, exist_ok=True)
    tasks = []
    for index, batch in enumerate(batches, 1):
        files = "\n".join(f"- {extract_path(root, day, e['id'])}" for e in batch)
        text = dv.NOTE_TASK_TEMPLATE.format(batch=index, batches=len(batches), files=files,
                                            example=batch[0]["id"], reader=dv.reader_lines(dv.load_profile(root)))
        task_file = folder / f"batch-{index:02d}.md"
        task_file.write_text(text, encoding="utf-8")
        tasks.append({"batch": index, "task_file": str(task_file), "ids": [e["id"] for e in batch]})
    plan = {"date": day.isoformat(), "batches": tasks, "notes_dir": str(dv.notes_dir(root, day)),
            "host_only": host_only}
    (folder / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    emit({"ok": True, **plan,
          "next": ("每个 batch 派一个豆包工作 CLI 并行读全文（notes-run 会自动派），每个会话把笔记写到自己工作目录的 notes/ 下；"
                   "然后 notes-collect --from <各工作目录> 收进 memory/notes/<日期>/。")})
    return 0


def collect_notes(root: Path, day: date, sources: list[Path]) -> dict:
    dv = daily_v16()
    target = dv.notes_dir(root, day)
    target.mkdir(parents=True, exist_ok=True)
    collected, rejected = [], {}
    day_extracts = load_day_extracts(root, day)
    extract_by_id = {e["id"]: e for e in day_extracts}
    for source in sources:
        folder = source / "notes" if (source / "notes").is_dir() else source
        for path in sorted(folder.glob("*.json")):
            try:
                note = json.loads(path.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError):
                rejected[path.name] = ["JSON 解析失败"]
                continue
            item_id = str(note.get("id") or path.stem) if isinstance(note, dict) else path.stem
            if item_id not in extract_by_id:
                rejected[path.name] = ["条目 ID 不属于今天"]
                continue
            problems = dv.validate_note(note, dv.short_id(item_id), extract=extract_by_id.get(item_id))
            if problems:
                rejected[path.name] = problems
                continue
            (target / f"{item_id}.json").write_text(json.dumps(note, ensure_ascii=False, indent=2), encoding="utf-8")
            collected.append(item_id)
    status = dv.notes_status(root, day, load_day_extracts(root, day), READ_OK_PREFIXES, pending_image_files)
    digest = root / "state" / f"notes-digest-{day.isoformat()}.md"
    digest.write_text(dv.notes_digest(root, day), encoding="utf-8")
    return {"collected": sorted(set(collected)), "rejected": rejected, "status": status, "digest": str(digest)}


def command_notes_collect(args: argparse.Namespace) -> int:
    root = root_path(args.root)
    day = parse_day(args.date, root)
    result = collect_notes(root, day, [Path(p) for p in args.sources])
    emit({"ok": result["status"]["ok"], **result})
    return 0 if result["status"]["ok"] else 2


def command_notes_check(args: argparse.Namespace) -> int:
    dv = daily_v16()
    root = root_path(args.root)
    day = parse_day(args.date, root)
    status = dv.notes_status(root, day, load_day_extracts(root, day), READ_OK_PREFIXES, pending_image_files)
    emit({"ok": status["ok"], **status})
    return 0 if status["ok"] else 2


def command_notes_run(args: argparse.Namespace, runner=None) -> int:
    """notes-plan → 每批一个豆包工作 CLI 并行读全文 → notes-collect。缺的条目再补派一轮。"""
    root = root_path(args.root)
    day = parse_day(args.date, root)
    settings = v16_settings(root)
    code, plan = call_captured(command_notes_plan, root=str(root), date=day.isoformat(), workers=args.workers,
                               exclude_user_notes=getattr(args, "exclude_user_notes", False))
    batches = plan.get("batches") or []
    if args.only_missing:
        dv = daily_v16()
        missing = set(dv.notes_status(root, day, load_day_extracts(root, day), READ_OK_PREFIXES, pending_image_files)["missing"])
        batches = [b for b in batches if any(dv.short_id(i) in missing for i in b["ids"])]
    model = args.model or settings.get("notes_model") or None

    def one(batch: dict) -> dict:
        prompt = f"请完整阅读任务书 {batch['task_file']} 并严格照做：逐条读全文，把每条笔记写成 JSON 放到当前目录 notes/ 下。"
        return doubao_dispatch(settings, f"破万卷笔记{day.strftime('%m%d')}", f"batch{batch['batch']:02d}",
                               prompt, model=model, runner=runner)

    with ThreadPoolExecutor(max_workers=max(1, len(batches))) as pool:
        results = list(pool.map(one, batches))
    sources = [Path(r["workdir"]) for r in results if r.get("workdir")]
    collected = collect_notes(root, day, sources)
    emit({"ok": collected["status"]["ok"], "dispatched": len(batches),
          "runs": [{k: r.get(k) for k in ("ok", "workdir", "exit_code")} for r in results], **collected})
    return 0 if collected["status"]["ok"] else 2


def _resolve_daily_file(root: Path, day: date, file_path: str | Path | None = None) -> tuple[Path, bool]:
    official = (root / "daily" / f"{day.isoformat()}.md").resolve()
    target = Path(file_path).expanduser().resolve() if file_path else official
    return target, target != official


def _daily_body(root: Path, day: date, file_path: str | Path | None = None) -> str:
    path, _ = _resolve_daily_file(root, day, file_path)
    body, _fmt = split_daily_body(path.read_text(encoding="utf-8-sig"))
    return body


def own_words_text(root: Path, day: date) -> str:
    """v1.7：他自己写给自己的随笔原文（本机 extracts），评审用来核对摘要里引用的原话。"""
    dv = daily_v16()
    folder = root / "memory" / "extracts" / day.isoformat()
    lines = []
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        try:
            entry = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        text = str(entry.get("text") or "").strip()
        if str(entry.get("status") or "").startswith("用户原文") and text:
            lines.append(f"〔{dv.short_id(entry.get('id') or path.stem)}〕{entry.get('message_time') or ''}：{text}")
    return "\n".join(lines)


def judge_examples_text(root: Path) -> str:
    """v1.7：本机私有正反例 <数据目录>/profile/judge-examples.md（不进仓库）；没有就用仓库里的脱敏示例。"""
    path = root / "profile" / "judge-examples.md"
    try:
        return path.read_text(encoding="utf-8-sig").strip() if path.is_file() else ""
    except OSError:
        return ""


def write_judge_prompt(root: Path, day: date, body: str | None = None,
                       file_path: str | Path | None = None) -> tuple[Path, list[dict], str]:
    dv = daily_v16()
    vc = v2_candidates()
    target_path, is_candidate = _resolve_daily_file(root, day, file_path)
    body = _daily_body(root, day, target_path) if body is None else body
    sha = dv.body_sha(body)
    # v2.0.0：评审看当天全部笔记（含归属拆分字段）与上一轮结论（防跨轮翻案）
    notes_lines = []
    for path in sorted(dv.notes_dir(root, day).glob("*.json")):
        try:
            note = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        sid = dv.short_id(note.get("id") or path.stem)
        extra_attr = ""
        if note.get("quoted_text"):
            extra_attr += f"｜引用（非本人经历）：{note.get('quoted_text')}"
        notes_lines.append(
            f"〔{sid}〕{note.get('title') or ''}：{note.get('gist')}｜要点："
            + "；".join(note.get("points") or [])
            + extra_attr
        )
    prev_record = vc.load_previous_judge_record(root, day, current_sha=sha)
    prompt, sentences = dv.build_judge_prompt(
        body,
        dv.load_profile(root),
        "\n".join(notes_lines),
        own_words_text(root, day),
        judge_examples_text(root),
        prev_record=prev_record,
    )
    path = vc.judge_prompt_file(root, day, sha=sha, is_candidate=is_candidate)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(prompt, encoding="utf-8")
    return path, sentences, sha


def command_judge_prompt(args: argparse.Namespace) -> int:
    root = root_path(args.root)
    explicit_file = getattr(args, "file", None)
    inferred_day = v2_candidates().parse_day_from_filename(Path(explicit_file)) if explicit_file else None
    day = parse_day(args.date, root) if args.date else (inferred_day or parse_day(None, root))
    path, sentences, sha = write_judge_prompt(root, day, file_path=explicit_file)
    emit({"ok": True, "prompt_file": str(path), "sentences": len(sentences), "body_sha": sha,
          "next": "让与作者不同的模型（judge-run 默认派豆包 CLI 的评审模型）按该文件评审，结果用 judge-record 记录。"})
    return 0


def record_judge(root: Path, day: date, verdict_text: str, judge_model: str, writer_model: str,
                 body: str | None = None, file_path: str | Path | None = None) -> dict:
    dv = daily_v16()
    vc = v2_candidates()
    vj = v2_judge()
    target_path, is_candidate = _resolve_daily_file(root, day, file_path)
    body = _daily_body(root, day, target_path) if body is None else body
    sha = dv.body_sha(body)
    sentences = dv.judge_sentences(body)
    verdict = dv.extract_json(verdict_text)
    evaluation = dv.evaluate_verdict(verdict, sentences, body=body)
    independent = bool(judge_model) and judge_model.strip().lower() != (writer_model or "").strip().lower()
    if not independent:
        evaluation["pass"] = False
        evaluation["issues"] = ["评审模型必须与撰写模型不同（独立评审，不是自评）：" +
                                f"judge={judge_model or '未填'} writer={writer_model or '未填'}"] + evaluation.get("issues", [])
    history_before = vc.load_judge_history(root, day)
    history_path = root / "state" / f"judge-{day.isoformat()}-history.jsonl"
    record = {"date": day.isoformat(), "time": datetime.now().isoformat(timespec="seconds"),
              "body_sha": sha, "file": str(target_path), "is_candidate": is_candidate,
              "judge_model": judge_model, "writer_model": writer_model,
              "independent": independent, "pass": evaluation["pass"],
              "judge_invalid": bool(evaluation.get("judge_invalid", False)),
              "advisories": evaluation.get("advisories", []),
              "issues": evaluation["issues"],
              "scores": evaluation.get("scores"), "gates": evaluation.get("gates"),
              "flagged": evaluation.get("flagged"), "skipped": evaluation.get("skipped"),
              "stated_verdict": evaluation.get("stated_verdict"), "sentences": sentences,
              "verdict": verdict, "version": VERSION}
    issue_cls = vj.classify_judge_issues(record)
    budget = vj.round_budget_status(history_before, record)
    record["issue_category"] = issue_cls["category"]
    record["round_budget"] = budget

    path = vc.save_judge_record(root, day, sha, record, is_candidate=is_candidate)
    history_path.parent.mkdir(parents=True, exist_ok=True)
    with history_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(
            {k: record[k] for k in ("time", "body_sha", "file", "is_candidate", "judge_model", "pass", "judge_invalid", "issues", "scores", "issue_category")},
            ensure_ascii=False,
        ) + "\n")
    record["judge_file"] = str(path)
    return record


def _judge_result(record: dict) -> dict:
    verdict = record.get("verdict") if isinstance(record.get("verdict"), dict) else {}
    budget = record.get("round_budget") if isinstance(record.get("round_budget"), dict) else {}
    if record["pass"]:
        next_hint = (
            "候选稿评审通过：跑 finish-daily --file <候选稿> 验收，确认后跑 promote-daily 升级为正式版。"
            if record.get("is_candidate")
            else "评审通过：跑 finish-daily。"
        )
    elif record.get("judge_invalid"):
        next_hint = (
            "本次评审无效（评审输出夹带了可直接照抄的改写句，违背评审与写作解耦）："
            "无需改动日报正文，请直接重跑独立评审 judge-run。"
        )
    else:
        next_hint = budget.get("advice") or (
            "评审不通过：按 issues 逐条改写正文（事实/归属错必须修完，纯措辞类限 3 轮），再 validate-daily --strict 和 judge-run。"
        )
    return {"ok": record["pass"], "pass": record["pass"],
            "judge_invalid": bool(record.get("judge_invalid", False)),
            "advisories": record.get("advisories", []),
            "judge_file": record.get("judge_file"),
            "body_sha": record.get("body_sha"), "is_candidate": bool(record.get("is_candidate")),
            "judge_model": record["judge_model"], "writer_model": record["writer_model"],
            "scores": record.get("scores"), "gates": record.get("gates"), "issues": record["issues"],
            "issue_category": record.get("issue_category"), "round_budget": budget,
            "comment": verdict.get("comment"), "next": next_hint}


def command_judge_record(args: argparse.Namespace) -> int:
    root = root_path(args.root)
    explicit_file = getattr(args, "file", None)
    inferred_day = v2_candidates().parse_day_from_filename(Path(explicit_file)) if explicit_file else None
    day = parse_day(args.date, root) if args.date else (inferred_day or parse_day(None, root))
    settings = v16_settings(root)
    text = Path(args.verdict_file).read_text(encoding="utf-8-sig")
    record = record_judge(root, day, text, args.judge_model or settings.get("model") or "",
                          args.writer_model or settings.get("writer_model") or "",
                          file_path=explicit_file)
    emit(_judge_result(record))
    return 0 if record["pass"] else 2


def command_judge_run(args: argparse.Namespace, runner=None) -> int:
    root = root_path(args.root)
    explicit_file = getattr(args, "file", None)
    inferred_day = v2_candidates().parse_day_from_filename(Path(explicit_file)) if explicit_file else None
    day = parse_day(args.date, root) if args.date else (inferred_day or parse_day(None, root))
    settings = v16_settings(root)
    judge_model = args.model or settings.get("model") or DEFAULT_JUDGE_MODEL
    writer_model = args.writer_model or settings.get("writer_model") or DEFAULT_WRITER_MODEL
    try:
        judge_model = assert_allowed_doubao_model(judge_model, role="评审模型")
        writer_model = assert_allowed_doubao_model(writer_model, role="撰写模型")
    except ValueError as exc:
        emit({"ok": False, "error": str(exc)})
        return 2
    if judge_model.strip().lower() == writer_model.strip().lower():
        emit({"ok": False, "error": (
            "独立评审要用与撰写不同的模型：撰写默认 MiniMax M4 高速，评审请用 Kimi K3.1 Pro 高速"
            "（--model / --writer-model，或 config.json 的 v16.model / v16.writer_model）。"
        )})
        return 2
    prompt_file, sentences, sha = write_judge_prompt(root, day, file_path=explicit_file)
    prompt = (f"你是独立评审。请完整阅读 {prompt_file} ，严格按其中的评分标准逐句评审，"
              "只输出文件末尾要求的那一个 JSON；不要修改、创建或删除任何文件。")
    run = doubao_dispatch(settings, f"破万卷评审{day.strftime('%m%d')}", "judge", prompt, model=judge_model, runner=runner)
    record = record_judge(root, day, run.get("text") or "", judge_model, writer_model, file_path=explicit_file)
    result = _judge_result(record)
    result["dispatch"] = {k: run.get(k) for k in ("ok", "workdir", "result_md", "exit_code")}
    emit(result)
    return 0 if record["pass"] else 2


def write_sources_digest(root: Path, day: date) -> tuple[Path, int, int]:
    """v1.7：撰写今日摘要前回到原文——当天每条抽取的全文和他随笔的原话拼成 state/sources-<日期>.md（本机私有）。"""
    dv = daily_v16()
    folder = root / "memory" / "extracts" / day.isoformat()
    lines = [f"# 破万卷 {day.isoformat()} 原文底稿（写今日摘要前必读；本机私有，不上传）", "",
             "笔记只是索引。摘要的判断要回到这里的原文和他自己的原话。", ""]
    count = own = 0
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        try:
            entry = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        count += 1
        status = str(entry.get("status") or "")
        mine = status.startswith("用户原文")
        own += 1 if mine else 0
        sid = dv.short_id(entry.get("id") or path.stem)
        head = "他自己的原话" if mine else (entry.get("carrier") or entry.get("type") or "")
        lines.append(f"## 〔{sid}〕{head}｜{status}｜{entry.get('title') or ''}｜{entry.get('message_time') or ''}")
        text = str(entry.get("text") or "").strip()
        lines.append(text if text else f"（没有正文：{status}）")
        lines.append("")
    out = root / "state" / f"sources-{day.isoformat()}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")
    return out, count, own


def command_sources_digest(args: argparse.Namespace) -> int:
    root = root_path(args.root)
    day = parse_day(args.date, root)
    path, count, own = write_sources_digest(root, day)
    emit({"ok": True, "sources_file": str(path), "items": count, "own_words": own,
          "next": "写今日摘要前完整读这份原文底稿：第一句写判断，把外部材料和他自己的原话串起来。"})
    return 0


def command_regress(args: argparse.Namespace) -> int:
    """反例回归：把旧日报（如 v1.5.2 版 12-10 备份）当输入跑全部门控，必须判不合格。
    只报规则名与提示，不回显原文；用例文件留在本机数据目录，不进仓库。"""
    dv = daily_v16()
    root = root_path(args.root) if args.root else None
    profile = dv.load_profile(root) if root else {}
    results, all_blocked = [], True
    for file in args.files:
        path = Path(file)
        text = path.read_text(encoding="utf-8-sig")
        body, fmt = split_daily_body(text)
        violations = strict_body_violations(body, fmt, daily_rest(text), profile)
        if root and args.date:
            day = parse_day(args.date, root)
            violations += judge_gate_violations(root, day, body) if args.with_judge else []
        rules = sorted({v["rule"] for v in violations})
        expected = set(args.expect or [])
        missing = sorted(expected - set(rules))
        blocked = bool(violations) and not missing
        all_blocked &= blocked
        results.append({"file": str(path), "blocked": blocked, "rules": rules, "missing_expected": missing,
                        "violations": violations})
    emit({"ok": all_blocked, "cases": results})
    return 0 if all_blocked else 2


def command_doctor(args: argparse.Namespace) -> int:
    root = root_path(args.root)
    config = load_config(root)
    checks: dict = {"python": {"ok": True, "version": sys.version.split()[0]}}
    vt = video_tools()
    tools = vt.tool_status(config)
    ytdlp = vt.ytdlp_command(config)
    if ytdlp:
        try:
            completed = subprocess.run(ytdlp + ["--version"], capture_output=True, text=True, timeout=30)
            checks["yt_dlp"] = {"ok": completed.returncode == 0, "version": completed.stdout.strip(), "command": tools["yt_dlp"]}
        except Exception as exc:
            checks["yt_dlp"] = {"ok": False, "error": str(exc)}
    else:
        checks["yt_dlp"] = {"ok": False, "hint": "未安装 yt-dlp：python -m pip install --user -U yt-dlp（B站没字幕时下音频转写用）"}
    checks["ffmpeg"] = {"ok": bool(tools["ffmpeg"]), "path": tools["ffmpeg"],
                        **({} if tools["ffmpeg"] else {"hint": "未装 ffmpeg：winget install --id Gyan.FFmpeg -e --scope user"})}
    checks["local_asr"] = {"ok": bool(tools["asr_model"] and tools["sherpa_onnx"]), "model": tools["asr_model"],
                           "sherpa_onnx": tools["sherpa_onnx"]}
    checks["wechat_cache"] = {"enabled": wechat_cache_enabled(config)}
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
    ingest_zip.add_argument("--allow-other-chat", action="store_true", help="允许处理不止一个发送者的导出（默认拒绝：那是和别人的聊天）")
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

    validate = sub.add_parser("validate-daily", help="校验 v2.0 三层日报（摘要≤400字、收获8–15条≤1000字、分类档案）；--strict 严格门控（fail-closed）")
    validate.add_argument("--file", required=True)
    validate.add_argument("--root", help="显式数据目录（校验不在 daily/ 下的候选稿时传入）")
    validate.add_argument("--date", help="显式日期 YYYY-MM-DD（默认从文件名提取）")
    validate.add_argument("--limit", type=int, default=DAILY_LIMIT)
    validate.add_argument("--floor", type=int, default=DAILY_FLOOR,
                          help="今日摘要推荐字数下限（默认 350，v2.0 降为软提示 advisories）；传 0 关闭提示")
    validate.add_argument("--strict", action="store_true",
                          help="v2.0 硬性验收：三层结构、禁用写法、反例回归、归因、看图、覆盖率与逐篇笔记（定位不到数据根时 fail-closed）")
    validate.add_argument("--body-only", action="store_true",
                          help="仅做正文结构与反例校验，显式跳过数据目录四道门")
    validate.add_argument("--profile", help="画像文件（独立正文校验时用于归因校验）")
    validate.set_defaults(func=command_validate_daily)

    finish = sub.add_parser("finish-daily", help="v2.0.0 每日收尾：先 --strict 与独立评审验收，通过后再刷新今日材料并出结果摘要/弹窗；支持 --file 验收候选稿")
    finish.add_argument("--root", required=True)
    finish.add_argument("--date", help="YYYY-MM-DD，默认按配置时区或 --file 文件名取当天")
    finish.add_argument("--file", help="可选：指定候选稿路径（如 daily/2026-12-13-重写版.md），验收通过不自动覆盖正式版")
    finish.add_argument("--limit", type=int, default=DAILY_LIMIT)
    finish.add_argument("--agent-seconds", type=float, default=None, help="端到端耗时（秒），含阅读与撰写")
    finish.add_argument("--archive-dir", help="落盘存档目录（覆盖 config.archive_dir）")
    finish.add_argument("--no-popup", action="store_true", help="只验收与写摘要，不弹窗（仅补跑历史日期、候选稿、测试/批处理；当天正式日报会忽略它）")
    finish.add_argument("--give-up", action="store_true", help="仍不通过：不交付，但弹系统窗告知卡在哪条规则")
    finish.set_defaults(func=command_finish_daily)

    promote = sub.add_parser("promote-daily", help="v2.0.0 显式升级：将通过 --strict 与独立评审的候选稿升级为当天正式版，原正式版自动备份进 daily/archive/")
    promote.add_argument("--root", required=True)
    promote.add_argument("--date", help="YYYY-MM-DD，默认从 --file 文件名提取")
    promote.add_argument("--file", required=True, help="待升级的候选稿路径（如 daily/2026-12-13-重写版.md）")
    promote.add_argument("--limit", type=int, default=DAILY_LIMIT)
    promote.set_defaults(func=command_promote_daily)

    np_ = sub.add_parser("notes-plan", help="v1.6 阶段一：把读到全文的条目分批，写每批的豆包读全文任务书")
    np_.add_argument("--root", required=True)
    np_.add_argument("--date")
    np_.add_argument("--workers", type=int, default=None, help="并行批数（默认 config v16.notes_workers 或 5）")
    np_.add_argument("--exclude-user-notes", action="store_true", help="他自己的随笔不派给外部会话，由宿主自己写笔记")
    np_.set_defaults(func=command_notes_plan)

    nr = sub.add_parser("notes-run", help="v1.6 阶段一：notes-plan → 并行派豆包工作 CLI 逐篇读全文 → notes-collect")
    nr.add_argument("--root", required=True)
    nr.add_argument("--date")
    nr.add_argument("--workers", type=int, default=None)
    nr.add_argument("--model", help="笔记用的豆包模型（默认 doubao-defaults.json）")
    nr.add_argument("--only-missing", action="store_true", help="只补派还缺笔记的批次")
    nr.add_argument("--exclude-user-notes", action="store_true", help="他自己的随笔不派给豆包，由宿主自己写笔记后 notes-collect")
    nr.set_defaults(func=command_notes_run)

    nc = sub.add_parser("notes-collect", help="v1.6 收集各豆包会话 notes/ 下的逐篇笔记，校验后放进 memory/notes/<日期>/")
    nc.add_argument("--root", required=True)
    nc.add_argument("--date")
    nc.add_argument("--from", dest="sources", nargs="+", required=True, help="豆包会话工作目录（或其 notes 目录）")
    nc.set_defaults(func=command_notes_collect)

    nk = sub.add_parser("notes-check", help="v1.6 检查每条读到全文的条目是否都有合格笔记")
    nk.add_argument("--root", required=True)
    nk.add_argument("--date")
    nk.set_defaults(func=command_notes_check)

    jp = sub.add_parser("judge-prompt", help="v2.0 生成独立评审提示词（支持 --file 候选稿，自动回传上一轮通过句防翻案）")
    jp.add_argument("--root", required=True)
    jp.add_argument("--date")
    jp.add_argument("--file", help="可选：指定候选稿路径")
    jp.set_defaults(func=command_judge_prompt)

    jr = sub.add_parser("judge-record", help="v2.0 记录评审模型的 JSON 结论，按 (date, body_sha) 独立落盘")
    jr.add_argument("--root", required=True)
    jr.add_argument("--date")
    jr.add_argument("--file", help="可选：指定候选稿路径")
    jr.add_argument("--verdict-file", required=True)
    jr.add_argument("--judge-model")
    jr.add_argument("--writer-model")
    jr.set_defaults(func=command_judge_record)

    jn = sub.add_parser("judge-run", help="v2.0 派与撰写不同的豆包模型做独立评审并按 (date, body_sha) 独立记录")
    jn.add_argument("--root", required=True)
    jn.add_argument("--date")
    jn.add_argument("--file", help="可选：指定候选稿路径")
    jn.add_argument("--model", help="评审模型（默认 config v16.model）")
    jn.add_argument("--writer-model", help="撰写模型（默认 config v16.writer_model）")
    jn.set_defaults(func=command_judge_run)

    rg = sub.add_parser("regress", help="v1.6 反例回归：旧日报跑全部门控必须判不合格（只报规则名）")
    rg.add_argument("--files", nargs="+", required=True)
    rg.add_argument("--root", help="数据目录（读画像 facts 做归因校验）")
    rg.add_argument("--date")
    rg.add_argument("--expect", nargs="*", help="必须命中的规则名")
    rg.add_argument("--with-judge", action="store_true")
    rg.set_defaults(func=command_regress)

    sd = sub.add_parser("sources-digest", help="v1.7 写今日摘要前回到原文：把当天抽取全文和他随笔的原话拼成 state/sources-<日期>.md")
    sd.add_argument("--root", required=True)
    sd.add_argument("--date")
    sd.set_defaults(func=command_sources_digest)

    views = sub.add_parser("pending-views", help="v1.4.0 列出当天还没记录看图描述的图片（含总览图路径）")
    views.add_argument("--root", required=True)
    views.add_argument("--date", help="YYYY-MM-DD，默认按配置时区取当天")
    views.set_defaults(func=command_pending_views)

    record = sub.add_parser("record-view", help="v1.4.0 记下宿主看图后的画面描述（逐张 --file 或整组 --batch；也可 --json 一次多条）")
    record.add_argument("--root", required=True)
    record.add_argument("--date", help="YYYY-MM-DD，默认按配置时区取当天")
    record.add_argument("--id", help="条目 ID，如 20261209-006（--json 时可省略）")
    record.add_argument("--file", help="图片文件名（如 img03.jpg）或序号（如 3）")
    record.add_argument("--batch", action="store_true", help="整组一句说明（正文已读的文章配图）")
    record.add_argument("--desc", help="画面描述：看到了什么、图里的字（如实写，不编造）")
    record.add_argument("--json", dest="json_file",
                        help='JSON 文件：[{"id":"…","file":"img01.jpg","desc":"…"},{"id":"…","batch":true,"desc":"…"}]')
    record.set_defaults(func=command_record_view)

    prompt = sub.add_parser("print-daily-prompt", help="打印给 Agent 的完整每日执行卡（填入 Skill 目录、数据目录、日期、zip）")
    prompt.add_argument("--root", help="数据根目录；省略则保留占位符")
    prompt.add_argument("--skill-dir", help="Skill 安装目录，默认本包 po-wan-juan 目录")
    prompt.add_argument("--date", help="YYYY-MM-DD，默认按配置时区取当天")
    prompt.add_argument("--zip", help="今天的微信导出 zip 路径")
    prompt.add_argument("--auto-zip", action=argparse.BooleanOptionalAction, default=True,
                        help="未指定 --zip 时自动在 WeChatBridge 收件箱找当天最新导出（默认开启；--no-auto-zip 关闭）")
    prompt.add_argument("--json", dest="as_json", action="store_true", help="以 JSON 输出（含 text 字段）")
    prompt.set_defaults(func=command_print_daily_prompt)

    gscan = sub.add_parser("weekly-status", help="v2.2.0 扫描本周本机已有的三记好（三激好），只输出日期与来源文件名")
    gscan.add_argument("--root", help="数据目录；默认查找其上级目录的三激好留档等位置")
    gscan.add_argument("--date", help="YYYY-MM-DD，默认按配置时区取当天")
    gscan.add_argument("--source", action="append", help="追加三记好留档文件或目录，可重复")
    gscan.set_defaults(func=command_weekly_status)

    wval = sub.add_parser("validate-weekly", help="v2.2.0 校验周总结：含按日期的「本周三记好」与带原始链接的推荐文章")
    wval.add_argument("--root", help="数据目录；省略 --file 时校验 weekly/<ISO周>.md")
    wval.add_argument("--date", help="YYYY-MM-DD，默认按配置时区取当天")
    wval.add_argument("--file", help="周总结文件路径")
    wval.set_defaults(func=command_validate_weekly)

    coach = sub.add_parser("coach-profile", help="只报告本地画像 profile/coach-profile.json 的路径与填写状态（不打印内容）")
    coach.add_argument("--root", required=True)
    coach.set_defaults(func=command_coach_profile)

    empty_day = sub.add_parser(
        "ensure-empty-day",
        help="v2.0.2：无有效聊天记录时生成一日一档空日占位日报（正文写明不做破万卷分析）",
    )
    empty_day.add_argument("--root", required=True)
    empty_day.add_argument("--date", help="YYYY-MM-DD，默认按配置时区取当天")
    empty_day.add_argument("--force", action="store_true", help="覆盖已有同日日报")
    empty_day.set_defaults(func=command_ensure_empty_day)

    status = sub.add_parser("status", help="检查当天文件、档案确认状态、上次运行与失败清单")
    status.add_argument("--root", required=True)
    status.add_argument("--date", help="YYYY-MM-DD，默认按配置时区取当天")
    status.set_defaults(func=command_status)

    run_daily = sub.add_parser("run-daily", help="每日流水线：存档→归档→去重→逐条抽取→日摘草稿（幂等、可续跑、失败隔离、有预算）")
    run_daily.add_argument("--root", required=True)
    run_daily.add_argument("--zip", help="当天投喂 zip；可直接粘贴路径（带/不带引号）；已归档的同 zip 重跑只报 duplicate")
    run_daily.add_argument("--allow-other-chat", action="store_true", help="允许处理不止一个发送者的导出（默认拒绝）")
    run_daily.add_argument("--date", help="YYYY-MM-DD，默认按配置时区取当天")
    run_daily.add_argument("--budget", type=float, default=DEFAULT_BUDGET_SECONDS, help="本次运行总预算（秒），默认 1800")
    run_daily.add_argument("--item-timeout", type=float, default=DEFAULT_ITEM_TIMEOUT, help="单条抽取超时（秒），默认 90")
    run_daily.add_argument("--archive-dir", help="落盘存档目录（覆盖 config.archive_dir 与产品默认）")
    run_daily.add_argument("--no-archive", action="store_true", help="本次禁用落盘存档")
    run_daily.add_argument("--force", action="store_true",
                           help="v1.4.0：忽略已有抽取，全部重抽（回归/升级旧日数据用；不改已写好的日报正文）")
    run_daily.add_argument("--workers", type=int, default=None, help="网页/公众号并行抓取数（默认 config.fetch_workers 或 4）")
    run_daily.add_argument("--video", action="store_true",
                           help="v1.5.2：解析视频（默认不解析，视频条目标「视频未解析（默认模式）」）。用户说「解析视频」时加此开关")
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
    except (OSError, ValueError, json.JSONDecodeError, zipfile.BadZipFile) as exc:
        emit({"ok": False, "error": str(exc)})
        return 1


if __name__ == "__main__":
    sys.exit(main())
