"""edge-debug-helper.ps1 测试：无端口分支、确认门、干跑、安全守卫，
以及第4轮新增：日志（无敏感词）、junction 先于关闭、残留二次确认、
只结束无窗口 Edge 后台的过滤纯函数（合成对象）、pause 开关、启动增强诊断文案、.cmd pause。

绝不真重启 Edge、绝不真结束任何进程：只跑 -CheckOnly / -WhatIf / 拒绝确认分支；
「端口可用」分支用本地假 HTTP 端点模拟，不启动任何浏览器；
残留结束过滤用点源加载纯函数＋合成进程对象测试（点源只定义函数，不进入主流程）；
日志测试把 LOCALAPPDATA 重定向到临时目录，不污染真实日志。
"""

import http.server
import json
import os
import re
import socket
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "po-wan-juan" / "scripts" / "edge-debug-helper.ps1"
CMD = ROOT / "po-wan-juan" / "scripts" / "edge-debug-helper.cmd"
POWERSHELL = (
    Path(os.environ.get("SystemRoot", r"C:\Windows"))
    / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
)
# 合成测试路径（非个人路径）：过滤纯函数只认「映像路径=本机 Edge」
EDGE_PATH = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"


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
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="pwj-edge-helper-test-")
        cls.localappdata = Path(cls._tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def run_helper(self, *args, stdin="", localappdata=None):
        env = dict(os.environ)
        env["LOCALAPPDATA"] = str(localappdata or self.localappdata)
        return subprocess.run(
            [str(POWERSHELL), "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-File", str(SCRIPT), *args],
            input=stdin, capture_output=True, text=True, encoding="utf-8", timeout=90, env=env,
        )

    def run_ps_command(self, command):
        env = dict(os.environ)
        env["LOCALAPPDATA"] = str(self.localappdata)
        return subprocess.run(
            [str(POWERSHELL), "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command],
            input="", capture_output=True, text=True, encoding="utf-8", timeout=90, env=env,
        )

    def dot_source(self, body):
        # 点源只加载函数与变量（主流程有 InvocationName 守卫），绝不触碰真实进程
        return self.run_ps_command(". '" + str(SCRIPT).replace("'", "''") + "'; " + body)

    def read_log(self, localappdata=None):
        base = Path(localappdata) if localappdata else self.localappdata
        return (base / "PoWanJuan" / "edge-debug-helper.log").read_text(encoding="utf-8-sig")

    # ---- 既有分支（保留） ----

    def test_checkonly_reports_unavailable_without_touching_edge(self):
        port = closed_port()
        completed = self.run_helper("-CheckOnly", "-Port", str(port))
        self.assertEqual(completed.returncode, 2, completed.stderr)
        self.assertIn("调试端口不可用", completed.stdout)
        self.assertIn("edge-debug-helper", completed.stdout)
        # 第4轮：-CheckOnly 也打印启动增强/后台只读诊断与 edge://settings/system 指引
        self.assertIn("启动增强", completed.stdout)
        self.assertIn("edge://settings/system", completed.stdout)
        self.assertIn("绝不自动修改注册表/设置/策略", completed.stdout)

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

    # ---- 第4轮：日志 ----

    def test_checkonly_writes_timestamped_log_without_sensitive_words(self):
        with tempfile.TemporaryDirectory(prefix="pwj-log-") as td:
            completed = self.run_helper("-CheckOnly", "-Port", str(closed_port()), localappdata=td)
            self.assertEqual(completed.returncode, 2, completed.stderr)
            log = self.read_log(td)
            lines = [ln for ln in log.splitlines() if ln.strip()]
            self.assertTrue(lines)
            for ln in lines:
                self.assertRegex(ln, r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} ")
            self.assertIn("CheckOnly=True", log)
            self.assertIn("探测", log)
            self.assertIn("退出码 2", log)
            lowered = log.lower()
            for word in ("cookie", "token", "sessdata", "bili_jct", "password", "set-cookie"):
                self.assertNotIn(word, lowered)
            # 个人绝对路径不入日志（本机个人路径以 %LOCALAPPDATA% 写法记录）
            self.assertNotIn(os.environ.get("USERPROFILE", "C:\\Users\\nonexistent"), log)

    def test_whatif_writes_log_and_creates_no_junction(self):
        with tempfile.TemporaryDirectory(prefix="pwj-whatif-") as td:
            completed = self.run_helper("-WhatIf", "-Port", str(closed_port()), localappdata=td)
            self.assertEqual(completed.returncode, 0, completed.stderr)
            log = self.read_log(td)
            self.assertIn("WhatIf", log)
            self.assertIn("退出码 0", log)
            self.assertFalse((Path(td) / "PoWanJuan" / "edge-debug-profile").exists())

    # ---- 第4轮：junction 先于关闭流程 ----

    def test_junction_before_close_static_order(self):
        text = SCRIPT.read_text(encoding="utf-8-sig")
        ia = text.index("步骤A")
        ib = text.index("步骤B")
        self.assertLess(ia, ib)
        self.assertLess(text.index("Ensure-Junction", ia), ib)
        self.assertGreater(text.index("CloseMainWindow", ib), ib)
        self.assertGreater(text.index("Stop-Process -Id $k.Id"), ib)

    def test_whatif_output_orders_junction_before_close(self):
        with tempfile.TemporaryDirectory(prefix="pwj-order-") as td:
            completed = self.run_helper("-WhatIf", "-Port", str(closed_port()), localappdata=td)
            self.assertEqual(completed.returncode, 0, completed.stderr)
            # 临时档案下 junction 不存在 → WhatIf 先打印建 junction，再打印关窗计划
            self.assertIn("创建目录 junction", completed.stdout)
            self.assertIn("Edge 主窗口", completed.stdout)
            self.assertLess(
                completed.stdout.index("创建目录 junction"),
                completed.stdout.index("Edge 主窗口"),
            )
            self.assertFalse((Path(td) / "PoWanJuan" / "edge-debug-profile").exists())

    # ---- 第4轮：残留过滤纯函数（合成对象，绝不真结束进程） ----

    def test_residual_filter_only_windowless_edge(self):
        body = (
            "$ep = '" + EDGE_PATH + "'; "
            "$procs = @("
            "[pscustomobject]@{Id=101;Name='msedge';Path=$ep;MainWindowHandle=0},"
            "[pscustomobject]@{Id=102;Name='msedge';Path=$ep;MainWindowHandle=999},"
            "[pscustomobject]@{Id=103;Name='doubao';Path='C:\\Apps\\doubao.exe';MainWindowHandle=0},"
            "[pscustomobject]@{Id=104;Name='DoubaoWork';Path='C:\\Apps\\DoubaoWork.exe';MainWindowHandle=0},"
            "[pscustomobject]@{Id=105;Name='msedge';Path='C:\\fake\\msedge.exe';MainWindowHandle=0},"
            "[pscustomobject]@{Id=106;Name='msedge';Path='';MainWindowHandle=0},"
            "[pscustomobject]@{Id=107;Name='msedge.exe';Path=$ep.ToUpper();MainWindowHandle=0}"
            "); "
            "@(Select-EdgeKillable -Processes $procs -EdgePath $ep) | ForEach-Object { $_.Id } | ConvertTo-Json -Compress"
        )
        completed = self.dot_source(body)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        ids = json.loads(completed.stdout.strip())
        if isinstance(ids, int):
            ids = [ids]
        # 只有无窗口且映像路径=Edge 的 101/107 可结束；有窗口、豆包、路径不符/为空一律排除
        self.assertEqual(sorted(ids), [101, 107])

    def test_residual_filter_empty_edgepath_kills_nothing(self):
        body = (
            "$procs = @([pscustomobject]@{Id=1;Name='msedge';Path='" + EDGE_PATH + "';MainWindowHandle=0}); "
            "@(Select-EdgeKillable -Processes $procs -EdgePath '').Count"
        )
        completed = self.dot_source(body)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stdout.strip(), "0")

    def test_cmd_summary_strips_urls_tokens_titles_and_paths(self):
        body = (
            "Get-EdgeCmdSummary '\"C:\\x\\msedge.exe\" --type=renderer --lang=zh-CN "
            "\"https://example.com/watch?token=abc123\" \"Some Page Title\"'; "
            "Get-EdgeCmdSummary '\"C:\\x\\msedge.exe\" --no-startup-window --win-session-start'; "
            "Get-EdgeCmdSummary '\"C:\\x\\msedge.exe\" --user-data-dir=\"C:\\Profiles\\test\" --remote-debugging-port=9222'; "
            "Get-EdgeCmdSummary ''"
        )
        completed = self.dot_source(body)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        lines = [ln for ln in completed.stdout.splitlines() if ln.strip()]
        self.assertEqual(len(lines), 4, completed.stdout)
        self.assertEqual(lines[0], "--type=renderer")
        self.assertNotIn("example.com", completed.stdout)
        self.assertNotIn("abc123", completed.stdout)
        self.assertNotIn("Page Title", completed.stdout)
        self.assertEqual(lines[1], "--no-startup-window")
        self.assertIn("--remote-debugging-port=9222", lines[2])
        self.assertIn("--user-data-dir=(已设置)", lines[2])
        self.assertNotIn("C:\\Profiles", lines[2])
        self.assertEqual(lines[3], "(命令行不可读)")

    # ---- 第4轮：残留二次确认与强杀守卫（静态断言） ----

    def test_residual_second_confirmation_static(self):
        text = SCRIPT.read_text(encoding="utf-8-sig")
        self.assertIn("残留清单", text)
        self.assertIn("仅结束上述【无窗口】的 Edge 后台进程", text)
        self.assertIn("二次确认未通过", text)
        self.assertIn("绝不强杀有窗口进程", text)
        self.assertIn("Select-EdgeKillable -Processes", text)
        self.assertLess(text.index("残留清单"), text.index("仅结束上述【无窗口】的 Edge 后台进程"))
        self.assertLess(text.index("仅结束上述【无窗口】的 Edge 后台进程"), text.index("Stop-Process -Id $k.Id"))

    def test_stop_process_only_id_no_tree_no_taskkill(self):
        text = SCRIPT.read_text(encoding="utf-8-sig")
        self.assertNotIn("taskkill", text.lower())
        self.assertNotIn("-Tree", text)
        uses = re.findall(r"Stop-Process[^\r\n]*", text)
        self.assertTrue(uses)
        for use in uses:
            self.assertTrue(use.startswith("Stop-Process -Id"), use)

    # ---- 第4轮：pause 开关与 .cmd pause ----

    def test_pause_switch_and_cmd_pause(self):
        text = SCRIPT.read_text(encoding="utf-8-sig")
        self.assertIn("[switch]$NoPause", text)
        self.assertIn("按回车键退出", text)
        self.assertIn("Test-Interactive", text)
        self.assertIn("IsInputRedirected", text)
        self.assertIn("$Force -or $NoPause", text)
        cmd_text = CMD.read_text(encoding="utf-8-sig").lower()
        self.assertIn("pause", cmd_text)
        # 非交互（stdin 重定向）下带/不带 -NoPause 都不挂起、正常退出
        r1 = self.run_helper("-CheckOnly", "-NoPause", "-Port", str(closed_port()))
        self.assertEqual(r1.returncode, 2, r1.stderr)
        r2 = self.run_helper("-CheckOnly", "-Port", str(closed_port()), stdin="")
        self.assertEqual(r2.returncode, 2, r2.stderr)

    # ---- 第4轮：启动增强只读诊断文案 ----

    def test_startup_boost_advice_static_text(self):
        text = SCRIPT.read_text(encoding="utf-8-sig")
        for phrase in (
            "edge://settings/system",
            "启动增强",
            "关闭 Microsoft Edge 后继续运行后台扩展和应用",
            "MicrosoftEdgeAutoLaunch",
            "startup_boost",
            "background_mode",
            "绝不自动修改注册表/设置/策略",
        ):
            self.assertIn(phrase, text)

    # ---- 安全守卫（第4轮更新：允许二次确认后的 Stop-Process -Id，其余不变） ----

    def test_script_safety_guards(self):
        text = SCRIPT.read_text(encoding="utf-8-sig")
        # 绝不 taskkill/-Tree；只正常关闭主窗口；重启必须确认；恢复标签
        self.assertNotIn("taskkill", text.lower())
        self.assertNotIn("-Tree", text)
        self.assertIn("CloseMainWindow", text)
        self.assertIn("--restore-last-session", text)
        self.assertIn("Read-Host", text)
        self.assertIn("$Force", text)
        self.assertIn("ConfirmImpact = 'High'", text)
        self.assertIn("启动增强", text)
        self.assertIn("junction", text.lower())
        # 第4轮：过滤纯函数、豆包守卫注释、-NoPause、只读诊断
        self.assertIn("Select-EdgeKillable", text)
        self.assertIn("doubao", text.lower())
        self.assertIn("-NoPause", text)
        self.assertIn("edge://settings/system", text)


if __name__ == "__main__":
    unittest.main()