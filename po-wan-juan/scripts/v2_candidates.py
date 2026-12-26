#!/usr/bin/env python3
"""破万卷 v2.0.0：候选稿/重写版路径解析、按 (day, body_sha) 独立评审状态存储、
以及显式 promote-daily（原正式版自动归档备份 + 原子升级）。

只用标准库。绝不覆盖原件，所有历史正式版自动落盘到 daily/archive/。
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import date, datetime
from pathlib import Path

DATE_PREFIX_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})(?:[-_.].+)?$")


def parse_day_from_filename(path: Path) -> date | None:
    """从文件名提取前缀日期：支持 YYYY-MM-DD.md、YYYY-MM-DD-重写版.md、YYYY-MM-DD-v2.md。"""
    match = DATE_PREFIX_RE.match(Path(path).stem)
    if not match:
        return None
    try:
        return date.fromisoformat(match.group(1))
    except ValueError:
        return None


def _looks_managed_data_path(path: Path) -> tuple[bool, Path | None]:
    """判断文件是否位于破万卷数据目录内（daily/、daily/archive/ 或其上级含 config.json + memory/）。"""
    resolved = Path(path).expanduser().resolve()
    parent = resolved.parent
    if parent.name == "daily":
        return True, parent.parent
    if parent.name == "archive" and parent.parent.name == "daily":
        return True, parent.parent.parent
    for anc in (parent, parent.parent):
        if (anc / "config.json").is_file() and (anc / "memory").is_dir():
            return True, anc
    return False, None


def resolve_daily_context(
    path: Path,
    root: str | Path | None = None,
    day_str: str | None = None,
) -> dict:
    """解析日报/候选稿对应的数据根与日期。

    返回 dict:
      - located: (root_path, day_date) | None
      - explicit_or_managed: bool（是否显式传了 root/date 或文件在数据目录内）
      - error: str | None（fail-closed 时的错误说明）
      - is_candidate: bool（是否为非当天正式版 daily/<YYYY-MM-DD>.md 的候选稿）
    """
    resolved = Path(path).expanduser().resolve()
    managed, inferred_root = _looks_managed_data_path(resolved)
    explicit = bool(root or day_str)
    explicit_or_managed = explicit or managed

    final_root: Path | None = Path(root).expanduser().resolve() if root else inferred_root
    final_day: date | None = None
    if day_str:
        try:
            final_day = date.fromisoformat(str(day_str).strip())
        except ValueError:
            return {
                "located": None,
                "explicit_or_managed": True,
                "error": f"日期格式无效：{day_str}（应为 YYYY-MM-DD）",
                "is_candidate": False,
            }
    else:
        final_day = parse_day_from_filename(resolved)

    if not explicit_or_managed:
        return {
            "located": None,
            "explicit_or_managed": False,
            "error": None,
            "is_candidate": False,
        }

    if final_root is None:
        return {
            "located": None,
            "explicit_or_managed": True,
            "error": "无法定位数据目录：请将文件放在 <数据目录>/daily/ 下，或显式传入 --root <数据目录>。",
            "is_candidate": False,
        }
    if final_day is None:
        return {
            "located": None,
            "explicit_or_managed": True,
            "error": f"无法从文件名 {resolved.name} 解析日期：文件名须以 YYYY-MM-DD 开头，或显式传入 --date YYYY-MM-DD。",
            "is_candidate": False,
        }
    extracts_dir = final_root / "memory" / "extracts" / final_day.isoformat()
    if not extracts_dir.is_dir():
        return {
            "located": None,
            "explicit_or_managed": True,
            "error": (
                f"找不到当天抽取目录 {extracts_dir}：--strict 模式下不会静默跳过看图、覆盖率与逐篇笔记门控。"
            ),
            "is_candidate": False,
        }

    official = (final_root / "daily" / f"{final_day.isoformat()}.md").resolve()
    return {
        "located": (final_root, final_day),
        "explicit_or_managed": True,
        "error": None,
        "is_candidate": resolved != official,
    }


def judge_day_dir(root: Path, day: date) -> Path:
    return Path(root) / "state" / "judge" / day.isoformat()


def judge_sha_file(root: Path, day: date, sha: str) -> Path:
    short_sha = (sha or "unknown")[:16]
    return judge_day_dir(root, day) / f"{short_sha}.json"


def legacy_judge_file(root: Path, day: date) -> Path:
    return Path(root) / "state" / f"judge-{day.isoformat()}.json"


def judge_prompt_file(root: Path, day: date, sha: str | None = None, is_candidate: bool = False) -> Path:
    if is_candidate and sha:
        folder = judge_day_dir(root, day)
        folder.mkdir(parents=True, exist_ok=True)
        return folder / f"{sha[:16]}-prompt.md"
    return Path(root) / "state" / f"judge-{day.isoformat()}-prompt.md"


def load_judge_record(root: Path, day: date, sha: str) -> tuple[dict | None, Path | None]:
    """按 (day, body_sha) 优先读取独立评审记录，兼容回退旧的 state/judge-<day>.json。"""
    sha_path = judge_sha_file(root, day, sha)
    if sha_path.is_file():
        try:
            parsed = json.loads(sha_path.read_text(encoding="utf-8-sig"))
            return (parsed if isinstance(parsed, dict) else None), sha_path
        except (OSError, ValueError):
            return None, sha_path
    legacy = legacy_judge_file(root, day)
    if legacy.is_file():
        try:
            parsed = json.loads(legacy.read_text(encoding="utf-8-sig"))
            return (parsed if isinstance(parsed, dict) else None), legacy
        except (OSError, ValueError):
            return None, legacy
    return None, None


def save_judge_record(
    root: Path,
    day: date,
    sha: str,
    record: dict,
    *,
    is_candidate: bool = False,
) -> Path:
    """落盘评审记录：始终写入 state/judge/<day>/<sha[:16]>.json；
    仅对正式版同步写入旧路径 state/judge-<day>.json，绝不覆盖原正式版的评审记录。
    """
    sha_path = judge_sha_file(root, day, sha)
    sha_path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(record, ensure_ascii=False, indent=2)
    sha_path.write_text(payload, encoding="utf-8")
    if not is_candidate:
        legacy = legacy_judge_file(root, day)
        legacy.parent.mkdir(parents=True, exist_ok=True)
        legacy.write_text(payload, encoding="utf-8")
        return legacy
    return sha_path


def load_previous_judge_record(root: Path, day: date, current_sha: str | None = None) -> dict | None:
    """读取当天最近一次评审记录（优先不同 body_sha 的上一轮，用于防跨轮翻案）。"""
    candidates: list[tuple[str, dict]] = []
    folder = judge_day_dir(root, day)
    if folder.is_dir():
        for path in folder.glob("*.json"):
            try:
                rec = json.loads(path.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError):
                continue
            if isinstance(rec, dict) and rec.get("verdict"):
                candidates.append((str(rec.get("time") or ""), rec))
    legacy = legacy_judge_file(root, day)
    if legacy.is_file():
        try:
            rec = json.loads(legacy.read_text(encoding="utf-8-sig"))
            if isinstance(rec, dict) and rec.get("verdict"):
                candidates.append((str(rec.get("time") or ""), rec))
        except (OSError, ValueError):
            pass
    if not candidates:
        return None
    candidates.sort(key=lambda pair: pair[0], reverse=True)
    for _, rec in candidates:
        if not current_sha or rec.get("body_sha") != current_sha:
            return rec
    return candidates[0][1]


def load_judge_history(root: Path, day: date) -> list[dict]:
    """读取当天评审历史 jsonl。"""
    history_path = Path(root) / "state" / f"judge-{day.isoformat()}-history.jsonl"
    if not history_path.is_file():
        return []
    out: list[dict] = []
    for line in history_path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
            if isinstance(item, dict):
                out.append(item)
        except ValueError:
            continue
    return out


def promote_daily_candidate(
    root: Path,
    day: date,
    candidate_file: Path,
    body_sha: str,
    *,
    timestamp: str | None = None,
) -> dict:
    """将已通过 --strict 与独立评审的候选稿显式升级为当天正式版。

    - 若原正式版 daily/<day>.md 存在且不是同一文件，先备份到 daily/archive/<day>-v<时间戳>.md。
    - 用临时文件 + os.replace 原子写入新正式版。
    - 将候选稿的 per-sha 评审记录同步到 legacy state/judge-<day>.json，保证升级后门控连续有效。
    """
    root = Path(root).expanduser().resolve()
    candidate = Path(candidate_file).expanduser().resolve()
    if not candidate.is_file():
        raise FileNotFoundError(f"候选稿不存在：{candidate}")

    official = (root / "daily" / f"{day.isoformat()}.md").resolve()
    official.parent.mkdir(parents=True, exist_ok=True)

    archived_previous: Path | None = None
    if official.is_file() and official != candidate:
        archive_dir = root / "daily" / "archive"
        archive_dir.mkdir(parents=True, exist_ok=True)
        stamp = timestamp or datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = archive_dir / f"{day.isoformat()}-v{stamp}.md"
        seq = 2
        while backup.exists():
            backup = archive_dir / f"{day.isoformat()}-v{stamp}-{seq}.md"
            seq += 1
        backup.write_bytes(official.read_bytes())
        archived_previous = backup

    if official != candidate:
        content = candidate.read_bytes()
        fd, tmp_name = tempfile.mkstemp(prefix=".promote-", suffix=".md", dir=str(official.parent))
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(content)
            os.replace(tmp_name, official)
        except Exception:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise

    rec, _ = load_judge_record(root, day, body_sha)
    synced_judge = None
    if isinstance(rec, dict) and rec.get("body_sha") == body_sha:
        legacy = legacy_judge_file(root, day)
        legacy.parent.mkdir(parents=True, exist_ok=True)
        legacy.write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
        synced_judge = str(legacy)

    return {
        "promoted_from": str(candidate),
        "official_file": str(official),
        "archived_previous": str(archived_previous) if archived_previous else None,
        "body_sha": body_sha,
        "synced_judge": synced_judge,
    }
