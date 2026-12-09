"""v1.3.0：结果弹窗三选项、无超时、人类日报路径优先、旧接口保留。"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "po-wan-juan" / "scripts"))
import powanjuan  # noqa: E402

SHOW_RESULT = ROOT / "po-wan-juan" / "scripts" / "show-result.ps1"


class ResultPopupV130Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="pwj-v130-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "数据"
        self.human = Path(self.temp.name) / "每日日报"
        (self.root / "daily").mkdir(parents=True)
        self.human.mkdir(parents=True)
        day = "2026-12-04"
        body = "# 破万卷日报 2026-12-04\n\n## 今日摘要\n\n测试正文。\n"
        (self.root / "daily" / f"{day}.md").write_text(body, encoding="utf-8")
        (self.human / f"{day}.md").write_text(body, encoding="utf-8")
        self.summary_file = self.root / "state" / f"summary-{day}.json"
        self.summary_file.parent.mkdir(parents=True)
        self.summary = {
            "ok": True, "date": day, "data_root": str(self.root),
            "elapsed_pipeline_seconds": 3.0, "agent_seconds": 90.0,
            "range_start": "2026-12-04 10:00", "range_end": "2026-12-04 20:00",
            "messages_new": 2, "messages_dup": 1,
            "articles": 1, "image_text": 0, "videos": 0, "notes": 1, "images": 0,
            "daily_path": str(self.root / "daily" / f"{day}.md"),
            "summary_path": str(self.summary_file),
        }
        self.summary_file.write_text(json.dumps(self.summary, ensure_ascii=False), encoding="utf-8")

    def test_display_daily_path_prefers_human_junction(self):
        shown = powanjuan.display_daily_path(self.summary, root=self.root)
        self.assertEqual(shown, str(self.human / "2026-12-04.md"))

    def test_result_message_lists_three_choices_and_human_path(self):
        text = powanjuan.result_message(self.summary, root=self.root)
        self.assertIn("请选择：查看今日日报（默认） / 打开所在文件夹并复制路径 / 今天先不看。", text)
        self.assertIn(str(self.human / "2026-12-04.md"), text)
        self.assertNotIn("点确定打开完整日报", text)

    def test_script_has_no_timeout_and_three_buttons(self):
        text = SHOW_RESULT.read_text(encoding="utf-8-sig")
        for label in ("查看今日日报", "打开所在文件夹并复制路径", "今天先不看"):
            self.assertIn(label, text)
        self.assertIn("ShowDialog", text)
        self.assertIn("/select", text)
        self.assertIn("Clipboard", text)
        self.assertNotIn("OKCancel", text)
        self.assertNotRegex(text, r"(?i)auto[-_ ]?close")
        lowered = text.lower()
        self.assertNotIn("form.timeout", lowered)
        self.assertNotIn("system.windows.forms.timer", lowered)

    def test_print_message_and_noopen_still_work(self):
        ps = shutil.which("pwsh") or shutil.which("powershell")
        win = Path(r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe")
        if not ps and not win.exists():
            self.skipTest("no PowerShell")
        engine = ps or str(win)
        completed = subprocess.run(
            [engine, "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-File", str(SHOW_RESULT), "-SummaryPath", str(self.summary_file),
             "-PrintMessage", "-NoOpen"],
            capture_output=True, text=True, encoding="utf-8", timeout=90,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("查看今日日报", completed.stdout)
        self.assertIn("今天先不看", completed.stdout)
        self.assertIn(str(self.human / "2026-12-04.md"), completed.stdout)

    def test_windows_popup_still_detached(self):
        with mock.patch.dict("os.environ", {"POWANJUAN_POPUP": "windows"}), \
                mock.patch.object(powanjuan.subprocess, "Popen", **{"return_value.poll.return_value": None}) as popen, \
                mock.patch.object(powanjuan.subprocess, "run") as run, \
                mock.patch.object(powanjuan, "popup_window_visible", return_value=True):
            info = powanjuan.show_result_popup(self.summary, str(self.summary_file))
        self.assertTrue(info["shown"])
        run.assert_not_called()
        cmd = popen.call_args[0][0]
        self.assertTrue(any(str(c).endswith("show-result.ps1") for c in cmd))
        self.assertIn("请选择：查看今日日报", info["message"])


if __name__ == "__main__":
    unittest.main()
