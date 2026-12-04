import http.server
import json
import os
import socket
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "po-wan-juan" / "scripts" / "windows-reminder.ps1"
POWERSHELL = (
    Path(os.environ.get("SystemRoot", r"C:\Windows"))
    / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
)

REQUIRED_PHRASES = [
    "破万卷：这是今天的聊天记录",
    "今日执行卡",
    "SKILL.md",
    "coach-writing-standard.md",
    "run-daily",
    "finish-daily",
    "小动作",
    "zip",
    "不上传",
]
RETIRED_PHRASES = [
    "关联我的目标与评测集",
    "完整阅读索引",
    "22:01",
    "出阅读卡片＋日摘",
    "下面我粘贴今日记录",
    "卡片",
    "\\cards\\",
    "知识地图",
    "地图未就绪",
    "与你何干",
    "请使用破万卷处理我今天的每日投喂",
]


@unittest.skipUnless(os.name == "nt" and POWERSHELL.is_file(), "需要 Windows PowerShell 5.1")
class ReminderPromptTests(unittest.TestCase):
    def _run(self, *args):
        return subprocess.run(
            [str(POWERSHELL), "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-File", str(SCRIPT), *args],
            capture_output=True, text=True, encoding="utf-8", timeout=90,
        )

    def _assert_run_card(self, text):
        for phrase in REQUIRED_PHRASES:
            self.assertIn(phrase, text)
        self.assertIn("daily", text)
        self.assertIn("extracts", text)
        self.assertIn("give-up", text)
        for phrase in RETIRED_PHRASES:
            self.assertNotIn(phrase, text)

    def test_prompt_is_complete_run_card_with_placeholders(self):
        with tempfile.TemporaryDirectory(prefix="pwj-reminder-") as temp:
            data_root = Path(temp) / "虚构 数据"
            completed = self._run("-PrintPrompt")
            self.assertEqual(completed.returncode, 0, completed.stderr)
            self._assert_run_card(completed.stdout)
            self.assertIn("<SKILL目录>", completed.stdout)
            self.assertIn("<数据目录>", completed.stdout)
            self.assertIn("<请附上今天的微信聊天导出 zip>", completed.stdout)
            self.assertNotIn(str(data_root), completed.stdout)
            self.assertFalse(data_root.exists())
            self.assertNotIn("C:\\Users\\", completed.stdout)

    def test_prompt_with_paths_fills_root_and_does_not_create_it(self):
        with tempfile.TemporaryDirectory(prefix="pwj-reminder-") as temp:
            data_root = Path(temp) / "虚构 数据"
            skill_dir = ROOT / "po-wan-juan"
            completed = self._run(
                "-PrintPrompt",
                "-DataRoot", str(data_root),
                "-SkillDir", str(skill_dir),
                "-Date", "2026-12-04",
                "-NoAutoZip",
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            self._assert_run_card(completed.stdout)
            self.assertIn(str(data_root), completed.stdout)
            self.assertIn(str(skill_dir), completed.stdout)
            self.assertIn("2026-12-04", completed.stdout)
            self.assertFalse(data_root.exists())

    def test_default_time_and_task_name_are_unchanged(self):
        text = SCRIPT.read_text(encoding="utf-8-sig")
        self.assertIn("[string]$Time = '22:00'", text)
        self.assertIn("$TaskName = '破万卷-每日投喂提醒'", text)
        self.assertIn("$ScriptVersion = '1.2.0'", text)

    def test_port_check_only_outputs_json_without_side_effects(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        completed = self._run("-PortCheckOnly", "-Port", str(port))
        self.assertEqual(completed.returncode, 0, completed.stderr)
        data = json.loads(completed.stdout)
        self.assertEqual(data["port"], port)
        self.assertFalse(data["available"])

    def test_print_message_degraded_when_port_closed(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        completed = self._run("-PrintMessage", "-Port", str(port), "-NoAutoZip")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("今天 B站 CC 因 Edge 未开调试端口而降级", completed.stdout)
        self.assertIn("edge://settings/system", completed.stdout)
        self.assertIn("启动增强", completed.stdout)
        self.assertIn("关闭 Edge 后继续运行后台扩展和应用", completed.stdout)
        self.assertIn("edge-debug-helper.cmd", completed.stdout)
        self.assertIn("输入 Y", completed.stdout)
        self.assertIn("会重启 Edge，标签可恢复", completed.stdout)
        self.assertIn("其余流程照常", completed.stdout)
        self.assertIn("破万卷：这是今天的聊天记录", completed.stdout)
        self.assertIn("今日执行卡", completed.stdout)
        self.assertIn("请附上今天的微信聊天导出 zip", completed.stdout)
        self.assertIn("点确定后", completed.stdout)
        self.assertIn("复制到剪贴板", completed.stdout)
        self.assertNotIn("今晚的记录，不必都由你读", completed.stdout)
        self.assertNotIn("投喂提示词已复制", completed.stdout)
        self.assertNotIn("C:\\Users\\", completed.stdout)

    def test_print_message_no_degrade_when_port_open(self):
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body = b'{"Browser":"Fake/158.0"}'
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            completed = self._run("-PrintMessage", "-Port", str(server.server_address[1]), "-NoAutoZip")
            self.assertEqual(completed.returncode, 0, completed.stderr)
            self.assertNotIn("【B站字幕降级】", completed.stdout)
            self.assertIn("破万卷：这是今天的聊天记录", completed.stdout)
            self.assertIn("今日执行卡", completed.stdout)
            self.assertIn("点确定后", completed.stdout)
            self.assertIn("复制到剪贴板", completed.stdout)
            self.assertNotIn("今晚的记录，不必都由你读", completed.stdout)
        finally:
            server.shutdown()
            server.server_close()

    def test_script_has_single_reminder_dialog(self):
        text = SCRIPT.read_text(encoding="utf-8-sig")
        self.assertEqual(text.count("[System.Windows.Forms.MessageBox]::Show"), 0)
        self.assertIn("ShowDialog", text)
        self.assertNotIn("投喂提示词已复制", text)
        self.assertNotIn("剪贴板暂时不可用", text)
        self.assertNotIn("今晚的记录，不必都由你读", text)
        self.assertIn("今日执行卡", text)
        self.assertIn("daily-run-prompt.md", text)


if __name__ == "__main__":
    unittest.main()
