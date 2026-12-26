"""v2.1.3：当天正式日报的 finish-daily 忽略 --no-popup，照常弹「今日结果」窗；
补跑历史日期、候选稿仍可用 --no-popup 静默收尾。

全部用虚构数据与临时目录；弹窗一律 mock，不起 PowerShell、不真弹窗。
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import unittest
import zipfile
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import v16_support  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "po-wan-juan"
SPEC = importlib.util.spec_from_file_location("powanjuan_v213", SKILL / "scripts" / "powanjuan.py")
powanjuan = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(powanjuan)

FAKE_POPUP = {"method": "windows", "shown": True, "message": "x", "title": "破万卷·今日结果"}
NO_POPUP_RULE = "当天正式日报跑 finish-daily 时不要加 `--no-popup`"


def call(function, **kwargs):
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        code = function(SimpleNamespace(**kwargs))
    return code, json.loads(output.getvalue())


class NoPopupGuardV213Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="pwj-v213-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "synthetic-data"
        call(powanjuan.command_init, root=str(self.root), timezone="Asia/Shanghai")
        config_file = self.root / "config.json"
        config = json.loads(config_file.read_text(encoding="utf-8"))
        config["archive_dir"] = str(Path(self.temp.name) / "archive-store")
        config_file.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
        self.today = powanjuan.parse_day(None, self.root)
        self.yesterday = self.today - timedelta(days=1)

    def prepare(self, day) -> Path:
        text = day.isoformat()
        md = (f"**虚构用户** · {text} 12:03\n\n先做小，再做大。别想着一版就惊艳所有人。\n\n"
              f"**虚构用户** · {text} 14:30\n\n今天评审会上把导出报表那块砍了。\n")
        feed = Path(self.temp.name) / f"feed-{text}.zip"
        with zipfile.ZipFile(feed, "w") as handle:
            handle.writestr("虚构聊天.md", md)
        code, result = call(powanjuan.command_run_daily, root=str(self.root), zip=str(feed),
                            date=text, budget=600, item_timeout=30)
        self.assertEqual(code, 0, result)
        daily = Path(result["daily"])
        v16_support.make_deliverable(powanjuan, self.root, daily, text)
        return daily

    def finish(self, day, **extra):
        kwargs = dict(root=str(self.root), date=day.isoformat(), limit=400, agent_seconds=60.0,
                      archive_dir=None, no_popup=True, give_up=False, file=None)
        kwargs.update(extra)
        with mock.patch.object(powanjuan, "show_result_popup", return_value=dict(FAKE_POPUP)) as popup, \
                mock.patch.object(powanjuan, "show_fail_popup", return_value=dict(FAKE_POPUP)) as fail:
            code, result = call(powanjuan.command_finish_daily, **kwargs)
        return code, result, popup, fail

    def test_today_official_ignores_no_popup(self):
        self.prepare(self.today)
        code, result, popup, _ = self.finish(self.today)
        self.assertEqual(code, 0, result)
        popup.assert_called_once()
        self.assertNotEqual(result["popup"]["method"], "none")
        self.assertTrue(result["popup"]["no_popup_ignored"])
        self.assertIn("--no-popup", result["popup"]["no_popup_ignored_reason"])

    def test_today_official_without_date_flag_ignores_no_popup(self):
        self.prepare(self.today)
        code, result, popup, _ = self.finish(self.today, date=None)
        self.assertEqual(code, 0, result)
        popup.assert_called_once()
        self.assertTrue(result["popup"]["no_popup_ignored"])

    def test_today_official_without_flag_has_no_ignored_mark(self):
        self.prepare(self.today)
        code, result, popup, _ = self.finish(self.today, no_popup=False)
        self.assertEqual(code, 0, result)
        popup.assert_called_once()
        self.assertNotIn("no_popup_ignored", result["popup"])

    def test_past_day_keeps_no_popup(self):
        self.prepare(self.yesterday)
        code, result, popup, _ = self.finish(self.yesterday)
        self.assertEqual(code, 0, result)
        popup.assert_not_called()
        self.assertEqual(result["popup"]["method"], "none")
        self.assertFalse(result["popup"]["shown"])
        self.assertNotIn("no_popup_ignored", result["popup"])

    def test_today_candidate_keeps_no_popup(self):
        official = self.prepare(self.today)
        candidate = official.with_name(f"{self.today.isoformat()}-重写版.md")
        candidate.write_bytes(official.read_bytes())
        body, _ = powanjuan.split_daily_body(candidate.read_text(encoding="utf-8"))
        dv = powanjuan.daily_v16()
        verdict = Path(self.temp.name) / "verdict.json"
        verdict.write_text(v16_support.pass_verdict(dv.judge_sentences(body)), encoding="utf-8")
        code, rec = call(powanjuan.command_judge_record, root=str(self.root), date=self.today.isoformat(),
                         file=str(candidate), verdict_file=str(verdict),
                         judge_model="Kimi K3.1 Pro 高速", writer_model="MiniMax M4 高速")
        self.assertEqual(code, 0, rec)
        code, result, popup, fail = self.finish(self.today, file=str(candidate))
        self.assertEqual(code, 0, result)
        self.assertTrue(result["is_candidate"])
        popup.assert_not_called()
        fail.assert_not_called()
        self.assertNotIn("popup", result)

    def test_today_give_up_ignores_no_popup(self):
        daily = self.prepare(self.today)
        daily.write_text("# 破万卷日报 " + self.today.isoformat() + "\n\n## 今日摘要\n\n【待撰写】\n", encoding="utf-8")
        code, result, _, fail = self.finish(self.today, give_up=True)
        self.assertEqual(code, 2)
        fail.assert_called_once()
        self.assertTrue(result["popup"]["no_popup_ignored"])

    def test_run_card_and_skill_say_no_no_popup_today(self):
        card = powanjuan.render_daily_run_card(day=self.today)
        self.assertIn(f"# 破万卷 · 今日执行卡（v{powanjuan.VERSION}）", card)
        self.assertIn(NO_POPUP_RULE, card)
        skill = (SKILL / "SKILL.md").read_text(encoding="utf-8-sig")
        delivery = next(line for line in skill.splitlines() if "归档交付" in line)
        self.assertIn(NO_POPUP_RULE, delivery)


if __name__ == "__main__":
    unittest.main()
