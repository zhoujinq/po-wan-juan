"""edge-debug-helper.ps1 测试：无端口分支、确认门、干跑、安全守卫。

绝不真重启 Edge：只跑 -CheckOnly / -WhatIf / 拒绝确认分支；
「端口可用」分支用本地假 HTTP 端点模拟，不启动任何浏览器。
"""

import http.server
import json
import os
import socket
import subprocess
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "po-wan-juan" / "scripts" / "edge-debug-helper.ps1"
POWERSHELL = (
    Path(os.environ.get("SystemRoot", r"C:\Windows"))
    / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
)


def closed_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class FakeCDPHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/json/version":
            body = json.dumps({
                "Browser": "Fake/158.0",
                "webSocketDebuggerUrl": f"ws://127.0.0.1:{self.server.server_address[1]}/devtools/browser/fake",
            }).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, *args):
        pass


@unittest.skipUnless(os.name == "nt" and POWERSHELL.is_file(), "需要 Windows PowerShell 5.1")
class EdgeHelperTests(unittest.TestCase):
    def run_helper(self, *args, stdin=None):
        return subprocess.run(
            [str(POWERSHELL), "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-File", str(SCRIPT), *args],
            input=stdin, capture_output=True, text=True, encoding="utf-8", timeout=90,
        )

    def test_checkonly_reports_unavailable_without_touching_edge(self):
        port = closed_port()
        completed = self.run_helper("-CheckOnly", "-Port", str(port))
        self.assertEqual(completed.returncode, 2, completed.stderr)
        self.assertIn("调试端口不可用", completed.stdout)
        self.assertIn("edge-debug-helper", completed.stdout)

    def test_checkonly_reports_available_via_fake_endpoint(self):
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeCDPHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            port = server.server_address[1]
            completed = self.run_helper("-CheckOnly", "-Port", str(port))
            self.assertEqual(completed.returncode, 0, completed.stderr)
            self.assertIn("调试端口可用", completed.stdout)
            self.assertIn("Fake/158.0", completed.stdout)
        finally:
            server.shutdown()
            server.server_close()

    def test_whatif_plans_restart_without_acting(self):
        completed = self.run_helper("-WhatIf", "-Port", str(closed_port()))
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("What if", completed.stdout)
        self.assertIn("需要重启 Edge 才能开启调试端口", completed.stdout)

    def test_answer_no_cancels_without_closing_windows(self):
        completed = self.run_helper("-Port", str(closed_port()), stdin="N\n")
        self.assertEqual(completed.returncode, 1, completed.stderr)
        self.assertIn("已取消", completed.stdout)
        self.assertIn("未关闭任何窗口", completed.stdout)

    def test_noninteractive_without_force_cancels(self):
        completed = self.run_helper("-Port", str(closed_port()), stdin="")
        self.assertEqual(completed.returncode, 1, completed.stderr)
        self.assertIn("已取消", completed.stdout)

    def test_createshortcut_whatif_creates_nothing(self):
        desktop = Path(os.environ.get("USERPROFILE", "")) / "Desktop"
        lnk = desktop / "Edge（破万卷调试）.lnk"
        existed_before = lnk.exists()
        completed = self.run_helper("-CreateShortcut", "-WhatIf")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("What if", completed.stdout)
        self.assertEqual(lnk.exists(), existed_before)

    def test_script_safety_guards(self):
        text = SCRIPT.read_text(encoding="utf-8-sig")
        # 绝不强杀进程；只正常关闭主窗口；重启必须确认；恢复标签
        self.assertNotIn("taskkill", text.lower())
        self.assertNotIn("Stop-Process", text)
        self.assertIn("CloseMainWindow", text)
        self.assertIn("--restore-last-session", text)
        self.assertIn("Read-Host", text)
        self.assertIn("$Force", text)
        self.assertIn("ConfirmImpact = 'High'", text)
        self.assertIn("启动增强", text)  # 超时提示手动关的背景进程原因
        self.assertIn("junction", text.lower())


if __name__ == "__main__":
    unittest.main()