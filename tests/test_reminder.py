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
    "zip",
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
    "\\inbox\\",
    "\\daily\\",
    "\\memory\\",
    "\\archive\\",
    "请使用破万卷处理我今天的每日投喂",
]


@unittest.skipUnless(os.name == "nt" and POWERSHELL.is_file(), "需要 Windows PowerShell 5.1")
class ReminderPromptTests(unittest.TestCase):
    def test_prompt_is_exact_two_line_feed_without_side_effects(self):
        with tempfile.TemporaryDirectory(prefix="pwj-reminder-") as temp:
            data_root = Path(temp) / "虚构 数据"
            completed = subprocess.run(
                [
                    str(POWERSHELL),
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(SCRIPT),
                    "-PrintPrompt",
                    "-DataRoot",
                    str(data_root),
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=90,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            for phrase in REQUIRED_PHRASES:
                self.assertIn(phrase, completed.stdout)
            for phrase in RETIRED_PHRASES:
                self.assertNotIn(phrase, completed.stdout)
            # 提示词是固定两行＋zip 说明，不写死本机路径；不弹窗、不建任务、不创建数据目录。
            exact = (
                "破万卷：这是今天的聊天记录\n"
                "（请附上今天的微信聊天导出 zip；没有新内容可以直接略过。）"
            )
            self.assertEqual(completed.stdout.strip(), exact)
            self.assertIn("请附上今天的微信聊天导出 zip", completed.stdout)
            self.assertIn("没有新内容可以直接略过", completed.stdout)
            self.assertNotIn(str(data_root), completed.stdout)
            self.assertFalse(data_root.exists())

    def test_default_time_and_task_name_are_unchanged(self):
        text = SCRIPT.read_text(encoding="utf-8-sig")
        self.assertIn("[string]$Time = '22:00'", text)
        self.assertIn("$TaskName = '破万卷-每日投喂提醒'", text)

    def _run(self, *args):
        return subprocess.run(
            [str(POWERSHELL), "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-File", str(SCRIPT), *args],
            capture_output=True, text=True, encoding="utf-8", timeout=90,
        )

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
        completed = self._run("-PrintMessage", "-Port", str(port))
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("今天 B站 CC 因 Edge 未开调试端口而降级", completed.stdout)
        # 第5轮 t53u 新措辞：先关启动增强/后台两项，再双击 .cmd 输 Y；路径为 skill 相对写法
        self.assertIn("edge://settings/system", completed.stdout)
        self.assertIn("启动增强", completed.stdout)
        self.assertIn("关闭 Edge 后继续运行后台扩展和应用", completed.stdout)
        self.assertIn("edge-debug-helper.cmd", completed.stdout)
        self.assertIn("输入 Y", completed.stdout)
        self.assertIn("会重启 Edge，标签可恢复", completed.stdout)
        self.assertIn("其余流程照常", completed.stdout)
        self.assertIn("破万卷：这是今天的聊天记录", completed.stdout)
        self.assertIn("请附上今天的微信聊天导出 zip", completed.stdout)
        self.assertIn("没有新内容可以直接略过", completed.stdout)
        self.assertIn("点确定后复制到剪贴板", completed.stdout)
        self.assertNotIn("今晚的记录，不必都由你读", completed.stdout)
        self.assertNotIn("投喂提示词已复制", completed.stdout)
        # 不写个人绝对路径进文案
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
            completed = self._run("-PrintMessage", "-Port", str(server.server_address[1]))
            self.assertEqual(completed.returncode, 0, completed.stderr)
            self.assertNotIn("【B站字幕降级】", completed.stdout)
            # 主文案为两行投喂提示词，与端口无关，始终在场
            self.assertIn("破万卷：这是今天的聊天记录", completed.stdout)
            self.assertIn("请附上今天的微信聊天导出 zip", completed.stdout)
            self.assertIn("点确定后复制到剪贴板", completed.stdout)
            self.assertNotIn("今晚的记录，不必都由你读", completed.stdout)
        finally:
            server.shutdown()
            server.server_close()

    def test_script_has_only_one_reminder_messagebox(self):
        text = SCRIPT.read_text(encoding="utf-8-sig")
        self.assertEqual(text.count("[System.Windows.Forms.MessageBox]::Show"), 1)
        self.assertNotIn("投喂提示词已复制", text)
        self.assertNotIn("剪贴板暂时不可用", text)
        self.assertNotIn("今晚的记录，不必都由你读", text)
        self.assertIn("（请附上今天的微信聊天导出 zip；没有新内容可以直接略过。）", text)




if __name__ == "__main__":
    unittest.main()
