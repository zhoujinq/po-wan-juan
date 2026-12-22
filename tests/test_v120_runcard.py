"""v1.2.0 测试：完整每日执行卡、多模态规则落盘、finish-daily --give-up 失败弹窗。"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "po-wan-juan" / "scripts"))
import powanjuan  # noqa: E402

SKILL = ROOT / "po-wan-juan"


class RunCardTests(unittest.TestCase):
    def test_template_has_placeholders_and_rules(self):
        text = (SKILL / "references" / "daily-run-prompt.md").read_text(encoding="utf-8")
        for must in ("{{SKILL_DIR}}", "{{DATA_ROOT}}", "{{DATE}}", "路径从上一条消息里取", "解析视频",
                     "SKILL.md", "每日流程", "run-daily", "finish-daily", "今日收获", "notes-run", "judge-run",
                     "看过", "不编造", "不上传", "破万卷：这是今天的聊天记录"):
            self.assertIn(must, text)

    def test_card_is_short_and_procedure_lives_in_skill(self):
        """v1.5.0：执行卡只放每天变化的东西＋一个指向 SKILL.md 的指针＋交付物，5–10 行。"""
        text = (SKILL / "references" / "daily-run-prompt.md").read_text(encoding="utf-8")
        lines = [line for line in text.splitlines() if line.strip()]
        self.assertLessEqual(len(lines), 10)
        self.assertLessEqual(len(text), 1100)  # v1.5.2 卡片多一段视频模式说明；v1.6 三层说明替换原「小动作」段
        self.assertNotIn("小动作", text)
        for moved in ("pending-views", "record-view", "--give-up", "coach-profile.json", "## 红线", "必须"):
            self.assertNotIn(moved, text)
        skill = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        for must in ("## 每日流程", "run-daily", "pending-views", "record-view", "finish-daily", "--give-up",
                     "coach-writing-standard.md", "references/gold/", "coach-profile.json", "--force",
                     "今日收获", "分类档案", "350–400 字", "不上传", "不伪装微信客户端", "zip 路径取自上一条消息", "--video"):
            self.assertIn(must, skill)

    def test_render_keeps_placeholders(self):
        text = powanjuan.render_daily_run_card(
            skill_dir=None, data_root=None, day=date(2026, 12, 4), auto_zip=False,
        )
        self.assertIn("破万卷：这是今天的聊天记录", text)
        self.assertIn("今日执行卡", text)
        self.assertIn("2026-12-04", text)
        self.assertIn(powanjuan.PLACEHOLDER_SKILL_DIR, text)
        self.assertIn(powanjuan.PLACEHOLDER_DATA_ROOT, text)
        self.assertNotIn(powanjuan.PLACEHOLDER_ZIP, text)
        self.assertIn("run-daily", text)
        self.assertIn("finish-daily", text)

    def test_render_fills_paths(self):
        text = powanjuan.render_daily_run_card(
            skill_dir="/tmp/fake-skill",
            data_root="/tmp/fake-data",
            day="2026-12-04",
            zip_path="/tmp/chat.zip",
            auto_zip=False,
        )
        self.assertIn("fake-skill", text)
        self.assertIn("SKILL.md", text)
        self.assertTrue("fake-data" in text and "2026-12-04" in text)  # v1.7：删掉「对话里回复…日报路径」一句后，卡里仍有日期和数据目录
        self.assertNotIn("chat.zip", text)  # v1.5.2：zip 路径不进执行卡
        self.assertNotIn(powanjuan.PLACEHOLDER_SKILL_DIR, text)
        self.assertNotIn("{{SKILL_DIR}}", text)

    def test_find_today_wechat_zip_picks_latest(self):
        with tempfile.TemporaryDirectory(prefix="pwj-wechat-") as temp:
            base = Path(temp)
            folder = base / "WeChatBridge" / "Inbox" / "Ready" / "abc" / "files"
            folder.mkdir(parents=True)
            older = folder / "聊天记录_20261204_100000.zip"
            newer = folder / "聊天记录_20261204_221335.zip"
            import zipfile
            for path in (older, newer):
                with zipfile.ZipFile(path, "w") as zf:
                    zf.writestr("聊天记录.txt", "·我\n2026年12月4日 10:00\n今天的想法\n")
            import os
            os.utime(older, (1_000_000, 1_000_000))
            os.utime(newer, (2_000_000, 2_000_000))
            found = powanjuan.find_today_wechat_zip(
                date(2026, 12, 4), environ={"LOCALAPPDATA": str(base)},
            )
            self.assertEqual(found, newer)

    def test_find_today_wechat_zip_empty(self):
        with tempfile.TemporaryDirectory(prefix="pwj-wechat-empty-") as temp:
            found = powanjuan.find_today_wechat_zip(
                date(2026, 12, 4), environ={"LOCALAPPDATA": temp},
            )
            self.assertIsNone(found)

    def test_cli_print_daily_prompt_plain_text(self):
        parser = powanjuan.build_parser()
        args = parser.parse_args([
            "print-daily-prompt", "--no-auto-zip", "--date", "2026-12-04",
            "--skill-dir", "/tmp/fake-skill", "--root", "/tmp/fake-data",
        ])
        self.assertIs(args.func, powanjuan.command_print_daily_prompt)
        self.assertFalse(args.auto_zip)
        buf = __import__("io").StringIO()
        with mock.patch.object(powanjuan.sys, "stdout", buf):
            code = powanjuan.command_print_daily_prompt(args)
        self.assertEqual(code, 0)
        text = buf.getvalue()
        self.assertTrue(text.startswith("# 破万卷 · 今日执行卡"))
        self.assertIn("fake-data", text)
        self.assertNotIn('"ok":', text)

    def test_cli_json_flag(self):
        code, result = _call(
            powanjuan.command_print_daily_prompt,
            root="/tmp/fake-data", skill_dir="/tmp/fake-skill",
            date="2026-12-04", zip=None, auto_zip=False, as_json=True,
        )
        self.assertEqual(code, 0)
        self.assertTrue(result["ok"])
        self.assertIn("今日执行卡", result["text"])
        self.assertEqual(result["date"], "2026-12-04")


def _call(function, **kwargs):
    captured = __import__("io").StringIO()
    with mock.patch("sys.stdout", captured):
        code = function(__import__("argparse").Namespace(**kwargs))
    text = captured.getvalue().strip()
    return code, json.loads(text) if text else {}


class GiveUpPopupTests(unittest.TestCase):
    def test_placeholder_without_give_up_does_not_fail_popup(self):
        with tempfile.TemporaryDirectory(prefix="pwj-giveup-") as temp:
            root = Path(temp) / "data"
            _init(root)
            daily = root / "daily"
            daily.mkdir(parents=True, exist_ok=True)
            (daily / "2026-12-04.md").write_text(
                "# 破万卷日报 2026-12-04\n\n## 今日摘要\n\n【待撰写】\n\n---\n\n## 以下为非正文信息（今日材料 / 统计 / 降级 / 来源 / 路径）\n\n**今日材料**\n",
                encoding="utf-8",
            )
            with mock.patch.object(powanjuan, "show_fail_popup") as fail, \
                    mock.patch.object(powanjuan, "show_result_popup") as success:
                code, result = _call(
                    powanjuan.command_finish_daily,
                    root=str(root), date="2026-12-04", limit=400,
                    agent_seconds=None, archive_dir=None, no_popup=False, give_up=False,
                )
            self.assertEqual(code, 2)
            self.assertFalse(result["ok"])
            fail.assert_not_called()
            success.assert_not_called()
            self.assertNotIn("popup", result)

    def test_give_up_no_popup_returns_fail_message(self):
        with tempfile.TemporaryDirectory(prefix="pwj-giveup2-") as temp:
            root = Path(temp) / "data"
            _init(root)
            daily = root / "daily"
            daily.mkdir(parents=True, exist_ok=True)
            (daily / "2026-12-04.md").write_text(
                "# 破万卷日报 2026-12-04\n\n## 今日摘要\n\n【待撰写】\n\n---\n\n## 以下为非正文信息（今日材料 / 统计 / 降级 / 来源 / 路径）\n\n**今日材料**\n",
                encoding="utf-8",
            )
            with mock.patch.object(powanjuan, "show_fail_popup") as fail:
                code, result = _call(
                    powanjuan.command_finish_daily,
                    root=str(root), date="2026-12-04", limit=400,
                    agent_seconds=None, archive_dir=None, no_popup=True, give_up=True,
                )
            self.assertEqual(code, 2)
            self.assertFalse(result["ok"])
            fail.assert_not_called()
            self.assertEqual(result["popup"]["method"], "none")
            self.assertIn("未通过校验", result["popup"]["message"])
            self.assertIn("placeholder", result["popup"]["message"])
            self.assertIn("不要加 --give-up", result["popup"]["message"])

    def test_give_up_calls_fail_popup_once(self):
        with tempfile.TemporaryDirectory(prefix="pwj-giveup3-") as temp:
            root = Path(temp) / "data"
            _init(root)
            daily = root / "daily"
            daily.mkdir(parents=True, exist_ok=True)
            (daily / "2026-12-04.md").write_text(
                "# 破万卷日报 2026-12-04\n\n## 今日摘要\n\n【待撰写】\n\n---\n\n## 以下为非正文信息（今日材料 / 统计 / 降级 / 来源 / 路径）\n\n**今日材料**\n",
                encoding="utf-8",
            )
            fake = {"method": "stdout", "shown": False, "title": powanjuan.FAIL_POPUP_TITLE, "message": "x"}
            with mock.patch.object(powanjuan, "show_fail_popup", return_value=fake) as fail, \
                    mock.patch.object(powanjuan, "show_result_popup") as success:
                code, result = _call(
                    powanjuan.command_finish_daily,
                    root=str(root), date="2026-12-04", limit=400,
                    agent_seconds=None, archive_dir=None, no_popup=False, give_up=True,
                )
            self.assertEqual(code, 2)
            fail.assert_called_once()
            success.assert_not_called()
            self.assertEqual(result["popup"]["title"], powanjuan.FAIL_POPUP_TITLE)

    def test_cli_exposes_give_up_and_print_prompt(self):
        parser = powanjuan.build_parser()
        args = parser.parse_args(["finish-daily", "--root", "x", "--give-up"])
        self.assertTrue(args.give_up)
        args = parser.parse_args(["print-daily-prompt", "--no-auto-zip"])
        self.assertFalse(args.auto_zip)


def _init(root: Path):
    with mock.patch("sys.stdout", __import__("io").StringIO()):
        powanjuan.command_init(__import__("argparse").Namespace(root=str(root), timezone="Asia/Shanghai"))


class SkillAndAdapterV120Tests(unittest.TestCase):
    def test_skill_records_multimodal_and_runcard(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        for must in ("今日执行卡", "daily-run-prompt.md", "print-daily-prompt",
                     "看图能力理解画面", "SenseVoice-Small", "--give-up",
                     "没读到的条目不要编造"):
            self.assertIn(must, text)
        self.assertNotIn("用户每天只需两行提示词", text)

    def test_adapters_point_to_generated_card(self):
        for name in ("doubao-work.md", "generic-agent.md", "grok-bot.md", "workbuddy.md"):
            text = (SKILL / "adapters" / name).read_text(encoding="utf-8")
            self.assertIn("执行卡", text, name)
            self.assertIn("print-daily-prompt", text, name)
            self.assertIn("破万卷：这是今天的聊天记录", text, name)


if __name__ == "__main__":
    unittest.main()
