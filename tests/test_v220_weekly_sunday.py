"""v2.2.0 周日周总结与三记好：平日 / 周日分流。全部使用虚构数据。"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "po-wan-juan"
CLI = SKILL / "scripts" / "powanjuan.py"
REMINDER = SKILL / "scripts" / "windows-reminder.ps1"
PWSH = shutil.which("pwsh") or shutil.which("powershell")

SUNDAY = "2027-01-03"   # 2026-W53，周一 2026-12-28 至周日 2027-01-03
WEEKDAY = "2026-12-30"  # 周三

FICTION_THREE = "虚构好事甲：早睡了一小时\n虚构好事乙：跑完了三公里\n虚构好事丙：读完了一章书\n"
FICTION_ONE = "虚构好事丁：午饭吃得很香\n"


class WeeklySundayTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pwj-weekly-"))
        self.project = self.tmp / "虚构成果"
        self.root = self.project / "数据"
        self.root.mkdir(parents=True)
        self.archive = self.project / "三激好留档"
        self.archive.mkdir()
        # 虚构留档：一个汇总文件（多种日期写法）＋一个按日期命名的文件
        (self.archive / "虚构汇总.txt").write_text(
            "12月28日\n" + FICTION_THREE + "\n12-29\n" + FICTION_ONE + "\n12.31\n" + FICTION_THREE,
            encoding="utf-8")
        (self.archive / "1月1日-虚构.txt").write_text(FICTION_ONE, encoding="utf-8")
        # 12月30日、1月2日、1月3日 故意缺失

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def cli(self, *args):
        return subprocess.run([sys.executable, str(CLI), *args], capture_output=True,
                              text=True, encoding="utf-8", timeout=120)

    def card(self, day):
        done = self.cli("print-daily-prompt", "--root", str(self.root), "--date", day, "--no-auto-zip")
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def status(self, day):
        done = self.cli("weekly-status", "--root", str(self.root), "--date", day)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    # ---- 平日 ----
    def test_weekday_card_asks_only_for_chat_records(self):
        card = self.card(WEEKDAY)
        self.assertIn("破万卷：这是今天的聊天记录", card)
        self.assertIn("今日执行卡（v2.2.0）", card)
        self.assertIn("--no-popup", card)
        for word in ("三记好", "三激好", "周总结", "周日"):
            self.assertNotIn(word, card)

    def test_weekday_status_ends_after_daily(self):
        info = self.status(WEEKDAY)
        self.assertFalse(info["is_sunday"])
        self.assertEqual(info["after_daily"], "end")

    # ---- 周日 ----
    def test_sunday_scan_lists_collected_and_missing_dates(self):
        info = self.status(SUNDAY)
        self.assertTrue(info["is_sunday"])
        self.assertEqual(info["label"], "2026-W53")
        self.assertEqual(info["collected"], ["2026-12-28", "2026-12-29", "2026-12-31", "2027-01-01"])
        self.assertEqual(info["missing"], ["2026-12-30", "2027-01-02", "2027-01-03"])
        self.assertEqual(info["after_daily"], "weekly-summary")
        dumped = json.dumps(info, ensure_ascii=False)
        self.assertNotIn("虚构好事", dumped, "扫描结果不应带出三记好正文")

    def test_sunday_card_merges_chat_and_missing_gratitude(self):
        card = self.card(SUNDAY)
        self.assertIn("破万卷：这是今天的聊天记录", card)
        self.assertIn("周日周总结", card)
        self.assertIn("1月2日（周六）22:00 后到今天 22:00 前", card)
        self.assertIn("已有 12月28日、12月29日、12月31日、1月1日", card)
        self.assertIn("请补充这些日期的三记好：12月30日、1月2日、1月3日", card)
        self.assertNotIn("请补充这些日期的三记好：12月28日", card)
        self.assertIn("finish-daily 交付后不要结束", card)
        self.assertIn("带原始链接", card)
        self.assertNotIn("虚构好事", card)

    def test_sunday_card_when_all_days_collected(self):
        (self.archive / "虚构补齐.md").write_text(
            "2026-12-30\n" + FICTION_ONE + "\n2027年1月2日\n" + FICTION_THREE + "\n1月3日\n" + FICTION_ONE,
            encoding="utf-8")
        card = self.card(SUNDAY)
        self.assertIn("本周每天的三记好本机都已有，不用再提供", card)

    def _weekly(self, gratitude_lines, link=True):
        weekly = self.root / "weekly" / "2026-W53.md"
        weekly.parent.mkdir(exist_ok=True)
        rec = "- 原始链接：https://example.com/fiction-article\n" if link else "- 原始链接：\n"
        weekly.write_text(
            "# 2026-W53 · 本周亲读\n\n## 本周认知变化\n虚构正文。\n\n## 本周三记好（三激好，按日期）\n"
            + gratitude_lines + "\n## 本周唯一推荐（为什么对你此刻重要）\n- 标题与作者：虚构文章\n" + rec,
            encoding="utf-8")
        return weekly

    def test_sunday_weekly_summary_validation(self):
        weekly = self._weekly(
            "- 2026-12-28：" + "虚构好事甲；虚构好事乙；虚构好事丙\n"
            "- 2026-12-29：虚构好事丁\n"
            "- 2026-12-30：尚未收到\n"
            "- 2026-12-31：虚构好事甲；虚构好事乙；虚构好事丙\n"
            "- 2027-01-01：虚构好事丁\n"
            "- 2027-01-02：尚未收到\n"
            "- 2027-01-03：尚未收到\n\n")
        done = self.cli("validate-weekly", "--root", str(self.root), "--date", SUNDAY)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        text = weekly.read_text(encoding="utf-8")
        self.assertEqual(text.count("尚未收到"), 3)
        self.assertIn("https://example.com/fiction-article", text)

    def test_weekly_validation_catches_missing_pieces(self):
        self._weekly("- 2026-12-28：虚构好事丁\n\n", link=False)
        done = self.cli("validate-weekly", "--root", str(self.root), "--date", SUNDAY)
        self.assertEqual(done.returncode, 2)
        issues = json.loads(done.stdout)["issues"]
        self.assertTrue(any("2026-12-29" in i for i in issues))
        self.assertTrue(any("原始链接" in i for i in issues))

    def test_finish_daily_reports_after_daily(self):
        sys.path.insert(0, str(SKILL / "scripts"))
        import importlib.util
        spec = importlib.util.spec_from_file_location("pwj_cli_weekly_test", CLI)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        from datetime import date
        self.assertEqual(mod.weekly_after_daily(self.root, date(2026, 12, 30)), {"after_daily": "end"})
        sunday = mod.weekly_after_daily(self.root, date(2027, 1, 3))
        self.assertEqual(sunday["after_daily"], "weekly-summary")
        self.assertEqual(sunday["weekly"]["gratitude_missing"], ["2026-12-30", "2027-01-02", "2027-01-03"])
        self.assertIn("validate-weekly", sunday["weekly"]["next"])

    # ---- 日期识别 ----
    def _scan_lines(self, day, lines):
        import importlib.util
        from datetime import date
        spec = importlib.util.spec_from_file_location("pwj_weekly_date_test", SKILL / "scripts" / "weekly_summary.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        source = self.tmp / "日期识别-虚构.txt"
        source.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return mod, mod.scan_gratitude(date.fromisoformat(day), None, [str(source)])

    def test_numbered_lists_are_not_mistaken_for_dates(self):
        cases = [
            ("2027-01-03", "1. 3点虚构内容"),
            ("2027-01-03", "1. 2天虚构内容"),
            ("2026-02-15", "2. 10分钟虚构运动"),
            ("2027-01-03", "1 .3点虚构内容"),
            ("2027-01-02", "1- 2天虚构内容"),
            ("2027-01-02", "1 /2天虚构内容"),
        ]
        for day, line in cases:
            with self.subTest(line=line):
                mod, info = self._scan_lines(day, [line])
                self.assertIsNone(mod.DATE_HEAD_RE.match(line))
                self.assertEqual(info["collected"], [])
        mod, info = self._scan_lines("2027-01-03", ["1.1", "1.100", "1月100日", "2027-01-021"])
        self.assertIsNone(mod.DATE_HEAD_RE.match("1.100"))
        self.assertIsNone(mod.DATE_HEAD_RE.match("1月100日"))
        self.assertIsNone(mod.DATE_HEAD_RE.match("2027-01-021"))
        self.assertEqual(info["collected"], ["2027-01-01"])

    def test_valid_date_formats_are_still_recognized(self):
        cases = [
            ("2026-12-27", "12月22日", "2026-12-22"),
            ("2026-12-13", "12-9", "2026-12-09"),
            ("2026-10-25", "10.23", "2026-10-23"),
            ("2027-01-03", "2026-12-28", "2026-12-28"),
            ("2027-01-03", "2026/12/28", "2026-12-28"),
            ("2026-12-27", "12月 22日", "2026-12-22"),
            ("2026-12-27", "12 月 22 日", "2026-12-22"),
            ("2027-01-03", "2026 年 12 月 28 日", "2026-12-28"),
            ("2027-01-03", "- 12/28 虚构记录", "2026-12-28"),
        ]
        for day, line, expected in cases:
            with self.subTest(line=line):
                _, info = self._scan_lines(day, [line])
                self.assertEqual(info["collected"], [expected])

    # ---- 文档入口 ----
    def test_docs_connect_sunday_flow(self):
        skill = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("## 每周亲读 / 周日周总结", skill)
        loop = (SKILL / "references" / "daily-loop.md").read_text(encoding="utf-8")
        self.assertIn("每周亲读 / 周日周总结", loop)
        self.assertNotIn("交付日摘后立即结束本轮", loop)
        tpl = (SKILL / "references" / "data-and-templates.md").read_text(encoding="utf-8")
        self.assertIn("## 本周三记好", tpl)
        self.assertIn("- 原始链接：", tpl)

    # ---- PowerShell 提醒 ----
    @unittest.skipUnless(PWSH, "需要 pwsh 或 Windows PowerShell")
    def test_reminder_script_weekday_and_sunday(self):
        def run(day, *extra):
            done = subprocess.run([PWSH, "-NoProfile", "-File", str(REMINDER), "-Date", day,
                                   "-DataRoot", str(self.root), *extra],
                                  capture_output=True, text=True, encoding="utf-8", timeout=120)
            self.assertEqual(done.returncode, 0, done.stderr)
            return done.stdout
        weekday = run(WEEKDAY, "-PrintPrompt")
        self.assertNotIn("三记好", weekday)
        self.assertNotIn("周总结", weekday)
        sunday = run(SUNDAY, "-PrintPrompt")
        self.assertIn("今日执行卡（v2.2.0）", sunday)
        self.assertIn("1月2日（周六）22:00 后到今天 22:00 前", sunday)
        self.assertIn("请补充这些日期的三记好：12月30日、1月2日、1月3日", sunday)
        self.assertNotIn("虚构好事", sunday)
        message = run(SUNDAY, "-PrintMessage")
        self.assertIn("【周日】", message)
        self.assertNotIn("【周日】", run(WEEKDAY, "-PrintMessage"))
        self.assertTrue(REMINDER.read_bytes().startswith(b"\xef\xbb\xbf"))


if __name__ == "__main__":
    unittest.main()
