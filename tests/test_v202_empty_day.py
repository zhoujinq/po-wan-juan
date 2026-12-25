"""v2.1.0：空日占位（一日一档）与 22 点执行卡同步。

规则：
- 某自然日无有效聊天记录时，仍生成 daily/<YYYY-MM-DD>.md（绝不合并多天）
- 正文明确写「当天没有聊天记录，不做破万卷分析」
- validate-daily / finish-daily 将其视为已完成的空日交付（非【待撰写】草稿）
- 执行卡须含 v2.1.0、carrier「贴图」说明与空日占位规则
"""

from __future__ import annotations

import io
import json
import re
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "po-wan-juan"
SCRIPTS = SKILL / "scripts"
sys.path.insert(0, str(SCRIPTS))

import powanjuan  # noqa: E402


DAY = date(2026, 12, 15)
EMPTY_MARK = "当天没有聊天记录，不做破万卷分析"


def call(func, **kwargs):
    buf = io.StringIO()
    with mock.patch.object(powanjuan, "emit", side_effect=lambda obj: buf.write(json.dumps(obj, ensure_ascii=False) + "\n")):
        code = func(SimpleNamespace(**kwargs))
    raw = buf.getvalue().strip()
    result = json.loads(raw.splitlines()[-1]) if raw else {}
    return code, result, raw


class EmptyDayDailyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="pwj-empty-day-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "data"
        call(powanjuan.command_init, root=str(self.root), timezone="Asia/Shanghai")

    def test_empty_day_builder_is_one_day_one_file(self):
        text = powanjuan.empty_day_daily(DAY)
        self.assertIn(f"# 破万卷日报 {DAY.isoformat()}", text)
        self.assertIn("## 今日摘要", text)
        self.assertIn(EMPTY_MARK, text)
        self.assertNotIn("【待撰写】", text)
        # 绝不出现其它日期
        self.assertNotRegex(text, r"2026-12-1[46]")
        self.assertTrue(powanjuan.is_empty_day_daily(text))

    def test_write_empty_day_creates_dated_file_only(self):
        result = powanjuan.write_empty_day_daily(self.root, DAY)
        path = self.root / "daily" / f"{DAY.isoformat()}.md"
        self.assertTrue(result["ok"])
        self.assertTrue(result["empty_day"])
        self.assertEqual(result["daily"], str(path))
        self.assertTrue(path.is_file())
        self.assertEqual(list(p.name for p in (self.root / "daily").glob("*.md")), [f"{DAY.isoformat()}.md"])
        self.assertIn(EMPTY_MARK, path.read_text(encoding="utf-8-sig"))

    def test_write_empty_day_is_idempotent_without_force(self):
        powanjuan.write_empty_day_daily(self.root, DAY)
        path = self.root / "daily" / f"{DAY.isoformat()}.md"
        path.write_text(path.read_text(encoding="utf-8-sig") + "\n# marker\n", encoding="utf-8")
        result = powanjuan.write_empty_day_daily(self.root, DAY)
        self.assertTrue(result["ok"])
        self.assertFalse(result.get("created", True))
        self.assertIn("# marker", path.read_text(encoding="utf-8-sig"))

    def test_validate_accepts_empty_day(self):
        path = self.root / "daily" / f"{DAY.isoformat()}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(powanjuan.empty_day_daily(DAY), encoding="utf-8")
        code, result, _ = call(powanjuan.command_validate_daily, file=str(path), limit=450, floor=350, strict=False)
        self.assertEqual(code, 0, result)
        self.assertTrue(result["ok"])
        self.assertTrue(result.get("empty_day"))
        self.assertEqual(result["gates"]["body"], "passed")
        self.assertEqual(result.get("violations"), [])

    def test_validate_strict_accepts_empty_day_without_notes(self):
        path = self.root / "daily" / f"{DAY.isoformat()}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(powanjuan.empty_day_daily(DAY), encoding="utf-8")
        code, result, _ = call(
            powanjuan.command_validate_daily,
            file=str(path),
            root=str(self.root),
            date=DAY.isoformat(),
            limit=450,
            floor=350,
            strict=True,
            body_only=False,
        )
        self.assertEqual(code, 0, result)
        self.assertTrue(result["ok"])
        self.assertTrue(result.get("empty_day"))
        self.assertNotIn("placeholder", [v.get("rule") for v in result.get("violations", [])])

    def test_body_status_empty_day(self):
        powanjuan.write_empty_day_daily(self.root, DAY)
        self.assertEqual(powanjuan.daily_body_status(self.root, DAY), "empty_day")

    def test_run_daily_without_items_writes_empty_day(self):
        code, result, _ = call(
            powanjuan.command_run_daily,
            root=str(self.root),
            date=DAY.isoformat(),
            zip=None,
            budget=30,
            item_timeout=5,
            force=False,
            workers=None,
            video=False,
            notify=False,
            archive_dir=None,
            no_archive=False,
            allow_other_chat=False,
        )
        self.assertEqual(code, 0, result)
        self.assertTrue(result["ok"])
        self.assertTrue(result.get("empty_day"))
        daily = self.root / "daily" / f"{DAY.isoformat()}.md"
        self.assertTrue(daily.is_file())
        self.assertIn(EMPTY_MARK, daily.read_text(encoding="utf-8-sig"))

    def test_finish_daily_accepts_empty_day(self):
        powanjuan.write_empty_day_daily(self.root, DAY)
        code, result, _ = call(
            powanjuan.command_finish_daily,
            root=str(self.root),
            date=DAY.isoformat(),
            file=None,
            give_up=False,
            no_popup=True,
            agent_seconds=None,
            archive_dir=None,
            limit=450,
        )
        self.assertEqual(code, 0, result)
        self.assertTrue(result["ok"])
        self.assertTrue(result.get("empty_day"))

    def test_ensure_empty_day_cli(self):
        code, result, _ = call(
            powanjuan.command_ensure_empty_day,
            root=str(self.root),
            date=DAY.isoformat(),
            force=False,
        )
        self.assertEqual(code, 0, result)
        self.assertTrue(result["ok"])
        self.assertTrue(result["empty_day"])
        self.assertTrue((self.root / "daily" / f"{DAY.isoformat()}.md").is_file())


class EmptyDayNoMergeTests(unittest.TestCase):
    def test_empty_day_filename_never_spans_range(self):
        text = powanjuan.empty_day_daily(date(2026, 11, 25))
        self.assertRegex(text.splitlines()[0], r"^# 破万卷日报 2026-11-25$")
        self.assertNotIn("~", text.splitlines()[0])
        self.assertNotIn("至", text.splitlines()[0])


class V202RunCardSyncTests(unittest.TestCase):
    def test_versions_are_v202(self):
        self.assertEqual(powanjuan.VERSION, "2.1.2")
        skill = (SKILL / "SKILL.md").read_text(encoding="utf-8-sig")
        self.assertIn("# 破万卷（v2.1.2）", skill)
        rem = (SCRIPTS / "windows-reminder.ps1").read_text(encoding="utf-8-sig")
        self.assertIn("v2.1.2", rem.splitlines()[0])
        self.assertIn("$ScriptVersion = '2.1.2'", rem)
        show = (SCRIPTS / "show-result.ps1").read_text(encoding="utf-8-sig")
        self.assertIn("v2.1.2", show.splitlines()[0])

    def test_run_card_mentions_tie_tu_carrier_and_empty_day(self):
        card = powanjuan.render_daily_run_card(day=DAY)
        self.assertIn("# 破万卷 · 今日执行卡（v2.1.2）", card)
        self.assertIn('carrier: "贴图"', card)
        self.assertIn(EMPTY_MARK, card)
        self.assertIn("一日一档", card)
        self.assertNotIn("{{VERSION}}", card)


if __name__ == "__main__":
    unittest.main()
