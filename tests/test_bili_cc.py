"""bili_cc 单元测试：CC 选择、降级链、cookie 零泄漏、脱敏、WS 帧编解码。

全部用虚构数据与 mock，不触网、不启动浏览器。虚构 cookie 值在运行时拼接，
避免守卫文件自身出现可被隐私扫描命中的字面量。
"""

import importlib.util
import json
import socket
import struct
import sys
import tempfile
import os
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "po-wan-juan" / "scripts" / "bili_cc.py"
SPEC = importlib.util.spec_from_file_location("bili_cc", SCRIPT)
bili_cc = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bili_cc)

FAKE_SESS = "FICTIONAL-" + "SESS" + "DATA-" + "0000000000000000"
FAKE_JCT = "FICTIONAL-" + "bili" + "_jct-" + "0000000000000000"
FAKE_JAR = {"SESS" + "DATA": FAKE_SESS, "bili" + "_jct": FAKE_JCT, "buvid3": "fictional-buvid"}


def fake_api_factory(subtitles, body=None, fail_with_secret=False):
    def fake_api(url, jar, timeout=20.0, send_cookies=True):
        if fail_with_secret:
            raise bili_cc.BiliCCError(f"网络错误 echo={FAKE_SESS}", secrets=tuple(jar.values()))
        if "web-interface/view" in url:
            return {"code": 0, "data": {"cid": 123, "title": "虚构视频标题", "duration": 600,
                                        "owner": {"name": "虚构UP"}}}
        if "player/v2" in url:
            return {"code": 0, "data": {"subtitle": {"subtitles": subtitles}}}
        return {"body": body if body is not None else [
            {"from": 0.0, "to": 2.0, "content": "第一句虚构字幕。"},
            {"from": 2.0, "to": 4.0, "content": "第二句虚构字幕。"},
        ]}
    return fake_api


class FetchSubtitleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="bili-cc-test-")
        self.addCleanup(self.temp.cleanup)
        self.out = Path(self.temp.name) / "out"
        self._orig_cookies = bili_cc.cookies_from_cdp
        self._orig_api = bili_cc.api_get
        bili_cc.cookies_from_cdp = lambda *a, **k: (dict(FAKE_JAR), "mock专用档", ["SESSDATA", "bili_jct"])
        self.addCleanup(self._restore)

    def _restore(self):
        bili_cc.cookies_from_cdp = self._orig_cookies
        bili_cc.api_get = self._orig_api

    def fetch(self, subtitles, **kwargs):
        bili_cc.api_get = fake_api_factory(subtitles)
        return bili_cc.fetch_subtitle("https://www.bilibili.com/video/BV1fictional/", self.out, **kwargs)

    def test_cc_preferred_over_ai_and_no_cookie_leak(self):
        result = self.fetch([
            {"lan": "ai-zh", "subtitle_url": "//example.com/ai.json", "ai_type": 1},
            {"lan": "zh-CN", "subtitle_url": "//example.com/cc.json", "ai_type": 0},
        ])
        self.assertTrue(result["ok"])
        self.assertEqual(result["level"], "cc")
        self.assertEqual(result["lan"], "zh-CN")
        self.assertEqual(result["chars"], len("第一句虚构字幕。第二句虚构字幕。"))
        self.assertEqual(result["segments_count"], 2)
        self.assertTrue(Path(result["text_file"]).is_file())
        self.assertTrue(result["login"])
        serialized = json.dumps(result, ensure_ascii=False)
        self.assertNotIn(FAKE_SESS, serialized)
        self.assertNotIn(FAKE_JCT, serialized)
        for path in self.out.glob("*"):
            self.assertNotIn(FAKE_SESS, path.read_text(encoding="utf-8"))

    def test_ai_fallback_when_no_cc(self):
        result = self.fetch([{"lan": "ai-zh", "subtitle_url": "//example.com/ai.json", "ai_type": 1}])
        self.assertTrue(result["ok"])
        self.assertEqual(result["level"], "ai")
        levels = [a["level"] for a in result["attempts"]]
        self.assertIn("cc", levels)
        self.assertIn("ai", levels)

    def test_none_marked_when_no_subtitles_and_no_asr(self):
        result = self.fetch([])
        self.assertTrue(result["ok"])
        self.assertEqual(result["level"], "none")
        self.assertEqual(result["chars"], 0)
        reasons = {a["level"]: a["result"] for a in result["attempts"]}
        self.assertEqual(reasons.get("cc"), "absent")
        self.assertEqual(reasons.get("asr"), "unavailable")
        self.assertEqual(reasons.get("none"), "marked")

    def test_asr_hook_used_when_configured(self):
        bili_cc.api_get = fake_api_factory([])
        cmd = f'"{sys.executable}" -c "print(1)"'
        result = bili_cc.fetch_subtitle("BV1fictional", self.out, asr_cmd=cmd)
        self.assertTrue(result["ok"])
        self.assertEqual(result["level"], "asr")

    def test_prefer_ai_skips_cc(self):
        result = self.fetch([
            {"lan": "zh-CN", "subtitle_url": "//example.com/cc.json"},
            {"lan": "ai-zh", "subtitle_url": "//example.com/ai.json"},
        ], prefer="ai")
        self.assertEqual(result["level"], "ai")
        skipped = [a for a in result["attempts"] if a["level"] == "cc"]
        self.assertEqual(skipped[0]["result"], "skipped")

    def test_error_messages_are_redacted(self):
        bili_cc.api_get = fake_api_factory([], fail_with_secret=True)
        result = bili_cc.fetch_subtitle("BV1fictional", self.out)
        self.assertFalse(result["ok"])
        self.assertIn("[REDACTED]", result["error"])
        self.assertNotIn(FAKE_SESS, json.dumps(result, ensure_ascii=False))

    def test_no_login_mode_skips_cookie_fetch(self):
        called = []
        bili_cc.cookies_from_cdp = lambda *a, **k: called.append(1) or ({}, "无登录", [])
        result = self.fetch([{"lan": "zh-CN", "subtitle_url": "//example.com/cc.json"}], no_login=True)
        self.assertEqual(called, [])
        self.assertFalse(result["login"])
        self.assertEqual(result["level"], "cc")

    def test_extract_bvid_from_share_url(self):
        self.assertEqual(
            bili_cc.extract_bvid("https://www.bilibili.com/video/BV1jLxS6iE9f/?share_source=copy_web"),
            "BV1jLxS6iE9f",
        )
        with self.assertRaises(bili_cc.BiliCCError):
            bili_cc.extract_bvid("https://example.com/no-bvid")


class CheckLoginTests(unittest.TestCase):
    def test_check_reports_presence_not_values(self):
        orig = bili_cc.cookies_from_cdp
        try:
            bili_cc.cookies_from_cdp = lambda *a, **k: (dict(FAKE_JAR), "mock", ["SESSDATA"])
            report = bili_cc.check_login(None, None)
            self.assertTrue(report["login"])
            self.assertNotIn(FAKE_SESS, json.dumps(report, ensure_ascii=False))
        finally:
            bili_cc.cookies_from_cdp = orig


class MiniWebSocketTests(unittest.TestCase):
    def test_frame_roundtrip_over_socketpair(self):
        client_sock, server_sock = socket.socketpair()
        self.addCleanup(client_sock.close)
        self.addCleanup(server_sock.close)
        ws = bili_cc.MiniWebSocket(client_sock)
        # 客户端发送（必须掩码）→ 服务端解析
        ws.send_text("你好 CDP")
        header = server_sock.recv(2)
        self.assertEqual(header[0], 0x81)
        self.assertTrue(header[1] & 0x80)
        length = header[1] & 0x7F
        mask = server_sock.recv(4)
        payload = server_sock.recv(length)
        decoded = bytes(b ^ mask[i % 4] for i, b in enumerate(payload)).decode("utf-8")
        self.assertEqual(decoded, "你好 CDP")
        # 服务端发送（不掩码）→ 客户端解析
        message = json.dumps({"id": 1, "result": {"cookies": []}}).encode("utf-8")
        server_sock.sendall(bytes([0x81, len(message)]) + message)
        self.assertEqual(json.loads(ws.recv_text()), {"id": 1, "result": {"cookies": []}})

    def test_long_frame_126_length(self):
        client_sock, server_sock = socket.socketpair()
        self.addCleanup(client_sock.close)
        self.addCleanup(server_sock.close)
        ws = bili_cc.MiniWebSocket(client_sock)
        text = "虚构长文本" * 100
        message = text.encode("utf-8")
        server_sock.sendall(bytes([0x81, 126]) + struct.pack(">H", len(message)) + message)
        self.assertEqual(ws.recv_text(), text)


class DetectTests(unittest.TestCase):
    def test_hints_for_locked_and_app_bound(self):
        orig = (bili_cc.find_browser, bili_cc.process_count, bili_cc.cookie_db_state)
        try:
            bili_cc.find_browser = lambda candidates: "虚构浏览器路径"
            bili_cc.process_count = lambda image: 5 if image == "msedge.exe" else 0
            bili_cc.cookie_db_state = lambda local, browser: {
                "cookie_db_exists": True,
                "cookie_db_locked": browser == "edge",
                "app_bound_encryption": True,
            }
            # LOCALAPPDATA 只在 Windows 存在；在任意 CI 平台上给一个虚构值
            with mock.patch.dict(os.environ, {"LOCALAPPDATA": "虚构LocalAppData"}):
                report = bili_cc.detect_browsers(None, None)
            self.assertTrue(report["ok"])
            self.assertTrue(any("独占锁" in h for h in report["hints"]))
            self.assertTrue(any("应用绑定加密" in h for h in report["hints"]))
        finally:
            bili_cc.find_browser, bili_cc.process_count, bili_cc.cookie_db_state = orig


class PortFirstPathTests(unittest.TestCase):
    """第2轮方案B：主端口(默认9222)优先；方案A仅当专用档已存在且已登录才兜底；降级可见。

    全部 mock，不触网、不启动浏览器。
    """

    MAIN_COOKIES = [{"name": "SESS" + "DATA", "value": FAKE_SESS},
                    {"name": "bili" + "_jct", "value": FAKE_JCT}]
    PUBLIC_ONLY = [{"name": "buvid3", "value": "fictional-buvid"}]

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="bili-port-test-")
        self.addCleanup(self.temp.cleanup)
        self.out = Path(self.temp.name) / "out"
        self.profile = Path(self.temp.name) / "dedicated-profile"
        self._orig = (bili_cc.wait_debugger, bili_cc.page_ws_url, bili_cc.cdp_get_cookies,
                      bili_cc.launch_edge, bili_cc.api_get, bili_cc.free_port)
        self.addCleanup(self._restore)
        self.port_calls = []
        self.launches = []
        self.main_open = False
        self.main_cookies = self.MAIN_COOKIES
        self.profile_cookies = []
        bili_cc.free_port = lambda: 49999
        bili_cc.api_get = fake_api_factory([])

        def wait(port, timeout=25.0):
            self.port_calls.append(port)
            if port == 49999:  # 兜底专用档 headless 端口
                return f"ws://127.0.0.1:{port}/devtools/browser/fake"
            if not self.main_open:
                raise bili_cc.BiliCCError(f"CDP 调试端口 {port} 未在 4s 内就绪：虚构拒绝连接")
            return f"ws://127.0.0.1:{port}/devtools/browser/fake"

        def page_ws(port, timeout=10.0):
            return f"ws://127.0.0.1:{port}/devtools/page/fake"

        def get_cookies(ws_url, urls, timeout=20.0):
            return list(self.profile_cookies if ":49999/" in ws_url else self.main_cookies)

        class FakeProc:
            pid = 424242

            def terminate(self):
                pass

            def wait(self, timeout=None):
                return 0

            def kill(self):
                pass

        def launch(profile_dir, port, headless, extra_args=None):
            self.launches.append((str(profile_dir), port, headless))
            return FakeProc()

        bili_cc.wait_debugger = wait
        bili_cc.page_ws_url = page_ws
        bili_cc.cdp_get_cookies = get_cookies
        bili_cc.launch_edge = launch

    def _restore(self):
        (bili_cc.wait_debugger, bili_cc.page_ws_url, bili_cc.cdp_get_cookies,
         bili_cc.launch_edge, bili_cc.api_get, bili_cc.free_port) = self._orig

    def test_default_port_9222_first_and_no_launch(self):
        self.main_open = True
        jar, source, present = bili_cc.cookies_from_cdp(None, None)
        self.assertEqual(self.port_calls[0], 9222)
        self.assertIn("主Edge调试端口(127.0.0.1:9222)", source)
        self.assertIn("SESSDATA", present)
        self.assertEqual(self.launches, [])
        self.assertNotIn(FAKE_SESS, json.dumps({"source": source, "present": present}, ensure_ascii=False))

    def test_port_unavailable_no_profile_is_visible_not_silent(self):
        attempts = []
        jar, source, present = bili_cc.cookies_from_cdp(None, None, attempts=attempts)
        self.assertEqual(jar, {})
        self.assertEqual(present, [])
        self.assertEqual(self.launches, [])
        port_entry = [a for a in attempts if a["level"] == "cdp-port"][0]
        self.assertEqual(port_entry["result"], "unavailable")
        self.assertIn("edge-debug-helper.ps1", port_entry["hint"])
        fallback = [a for a in attempts if a["level"] == "profile-fallback"][0]
        self.assertEqual(fallback["result"], "skipped")

    def test_port_unavailable_profile_exists_but_not_logged_in(self):
        self.profile.mkdir()
        attempts = []
        jar, source, present = bili_cc.cookies_from_cdp(self.profile, None, attempts=attempts)
        self.assertEqual(jar, {})
        self.assertEqual(len(self.launches), 1)  # 只拉起已存在的专用档检查登录态
        fallback = [a for a in attempts if a["level"] == "profile-fallback"][0]
        self.assertEqual(fallback["result"], "not-logged-in")

    def test_port_unavailable_logged_in_profile_fallback_used(self):
        self.profile.mkdir()
        self.profile_cookies = self.MAIN_COOKIES
        attempts = []
        jar, source, present = bili_cc.cookies_from_cdp(self.profile, None, attempts=attempts)
        self.assertIn("专用Edge档兜底", source)
        self.assertIn("SESSDATA", present)
        self.assertEqual(len(self.launches), 1)

    def test_port_zero_disables_main_path(self):
        attempts = []
        jar, source, present = bili_cc.cookies_from_cdp(None, 0, attempts=attempts)
        self.assertNotIn(9222, self.port_calls)
        skipped = [a for a in attempts if a["level"] == "cdp-port"][0]
        self.assertEqual(skipped["result"], "skipped")

    def test_fetch_marks_needs_action_and_degrade_chain_continues(self):
        result = bili_cc.fetch_subtitle("BV1fictional", self.out)
        self.assertTrue(result["ok"])  # 降级链继续，不静默失败
        self.assertEqual(result["level"], "none")
        self.assertEqual(result["needs_action"], "需B站登录/需开启Edge调试端口")
        self.assertEqual(result["login_path"], "none")
        levels = [a["level"] for a in result["attempts"]]
        for expected in ("cdp-port", "profile-fallback", "degrade", "cc", "asr", "none"):
            self.assertIn(expected, levels)
        serialized = json.dumps(result, ensure_ascii=False)
        self.assertNotIn(FAKE_SESS, serialized)

    def test_fetch_ai_degrade_still_marks_needs_action(self):
        bili_cc.api_get = fake_api_factory([{"lan": "ai-zh", "subtitle_url": "//example.com/ai.json"}])
        result = bili_cc.fetch_subtitle("BV1fictional", self.out)
        self.assertTrue(result["ok"])
        self.assertEqual(result["level"], "ai")
        self.assertEqual(result["needs_action"], "需B站登录/需开启Edge调试端口")

    def test_port_open_but_not_logged_in_marks_needs_action(self):
        self.main_open = True
        self.main_cookies = self.PUBLIC_ONLY
        result = bili_cc.fetch_subtitle("BV1fictional", self.out)
        self.assertFalse(result["login"])
        self.assertEqual(result["login_path"], "main-port")
        self.assertEqual(result["needs_action"], "需B站登录/需开启Edge调试端口")
        self.assertEqual(self.launches, [])

    def test_check_login_reports_hint_without_values(self):
        report = bili_cc.check_login(None, None)
        self.assertTrue(report["ok"])
        self.assertFalse(report["login"])
        self.assertIn("edge-debug-helper.ps1", report["hint"])
        self.assertNotIn(FAKE_SESS, json.dumps(report, ensure_ascii=False))


class UserExportTests(unittest.TestCase):
    """第3轮 A5：VCaption 导出 .md/.srt 作零登录兜底；显式贴时优先；格式不识别明确报错。

    全部合成假字幕，不触网、不取 cookie、不使用真实导出文件。
    """

    MD = (
        "# 虚构课程标题 [15-虚构/26虚构软件工程/虚构大学]\n\n"
        "> https://www.bilibili.com/video/BV1fictional/\n"
        ">\n"
        "> 虚构署名 2026-12-01 14:57:20\n\n"
        "## 虚构章节一\n\n"
        "00:00 第一句虚构字幕\n"
        "00:04 第二句虚构字幕\n"
        "## 虚构章节二\n"
        "01:02:03 长视频小时段虚构字幕\n"
    )
    SRT = (
        "1\n00:00:01,000 --> 00:00:03,000\n第一句虚构字幕\n\n"
        "2\n00:00:04,500 --> 00:00:06,000\n第二句虚构字幕\n"
    )

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="bili-export-test-")
        self.addCleanup(self.temp.cleanup)
        self.out = Path(self.temp.name) / "out"
        self._orig_cookies = bili_cc.cookies_from_cdp
        self._orig_api = bili_cc.api_get
        self.addCleanup(self._restore)

        def no_cookies(*args, **kwargs):
            raise AssertionError("用户导出优先模式不应取 cookie")

        bili_cc.cookies_from_cdp = no_cookies
        bili_cc.api_get = fake_api_factory([])

    def _restore(self):
        bili_cc.cookies_from_cdp = self._orig_cookies
        bili_cc.api_get = self._orig_api

    def write_export(self, name, text):
        path = Path(self.temp.name) / name
        path.write_text(text, encoding="utf-8")
        return path

    def test_parse_vcaption_md_mmss_and_hhmmss(self):
        data = bili_cc.parse_vcaption_export(self.MD)
        self.assertEqual(data["format"], "vcaption-md")
        self.assertEqual(data["title"], "虚构课程标题 [15-虚构/26虚构软件工程/虚构大学]")
        self.assertIn("BV1fictional", data["link"])
        self.assertEqual([s["from"] for s in data["segments"]], [0, 4, 3723])
        self.assertEqual(data["segments"][2]["content"], "长视频小时段虚构字幕")
        self.assertEqual(data["skipped_lines"], 0)

    def test_parse_srt(self):
        data = bili_cc.parse_srt(self.SRT)
        self.assertEqual(len(data["segments"]), 2)
        self.assertEqual(data["segments"][0]["from"], 1.0)
        self.assertEqual(data["segments"][0]["to"], 3.0)
        self.assertEqual(data["segments"][1]["content"], "第二句虚构字幕")

    def test_unrecognized_format_raises_clear_error(self):
        with self.assertRaises(bili_cc.BiliCCError) as ctx:
            bili_cc.parse_vcaption_export("# 只有标题\n\n没有任何时间戳行的虚构文本\n")
        self.assertIn("格式不识别", str(ctx.exception))
        with self.assertRaises(bili_cc.BiliCCError):
            bili_cc.parse_srt("没有时间轴的虚构文本\n")

    def test_fetch_priority_zero_login_and_source_label(self):
        path = self.write_export("虚构导出.md", self.MD)
        result = bili_cc.fetch_subtitle("https://www.bilibili.com/video/BV1fictional/",
                                        self.out, user_export=path)
        self.assertTrue(result["ok"])
        self.assertEqual(result["level"], "user-export")
        self.assertEqual(result["subtitle_source"], "用户导出(VCaption)")
        self.assertEqual(result["segments_count"], 3)
        self.assertFalse(result["login"])
        self.assertIsNone(result["needs_action"])
        self.assertIn("无需登录", result["cookie_source"])
        export_attempts = [a for a in result["attempts"] if a["level"] == "user-export"]
        self.assertEqual(export_attempts[0]["result"], "ok")
        self.assertEqual(export_attempts[0]["source"], "用户导出(VCaption)")
        text = Path(result["text_file"]).read_text(encoding="utf-8")
        self.assertEqual(text.splitlines()[0], "第一句虚构字幕")
        segments = json.loads(Path(result["subtitle_file"]).read_text(encoding="utf-8"))
        self.assertEqual(segments[0]["to"], 4)  # 下一段起点补齐 to

    def test_fetch_invalid_export_gives_clear_error(self):
        path = self.write_export("坏导出.md", "# 标题\n\n没有时间戳\n")
        result = bili_cc.fetch_subtitle("BV1fictional", self.out, user_export=path)
        self.assertFalse(result["ok"])
        self.assertIn("格式不识别", result["error"])

    def test_unsupported_extension_clear_error(self):
        path = self.write_export("导出.docx", self.MD)
        with self.assertRaises(bili_cc.BiliCCError) as ctx:
            bili_cc.load_user_export(path)
        self.assertIn("不支持", str(ctx.exception))

    def test_srt_export_supported(self):
        path = self.write_export("虚构导出.srt", self.SRT)
        result = bili_cc.fetch_subtitle("BV1fictional", self.out, user_export=path)
        self.assertTrue(result["ok"])
        self.assertEqual(result["subtitle_source"], "用户导出(SRT)")
        self.assertEqual(result["segments_count"], 2)

    def test_fallback_mode_after_login_tiers_before_asr(self):
        bili_cc.cookies_from_cdp = lambda *a, **k: ({}, "无登录（主Edge端口未开且无已登录专用档）", [])
        path = self.write_export("虚构导出.md", self.MD)
        # 有 CC 时 CC 优先（导出只作兜底）
        bili_cc.api_get = fake_api_factory([{"lan": "zh-CN", "subtitle_url": "//example.com/cc.json"}])
        result = bili_cc.fetch_subtitle("BV1fictional", self.out, user_export=path,
                                        user_export_priority=False)
        self.assertEqual(result["level"], "cc")
        # 无 CC/AI 时轮到导出，排在 ASR 之前
        bili_cc.api_get = fake_api_factory([])
        result = bili_cc.fetch_subtitle("BV1fictional", self.out, user_export=path,
                                        user_export_priority=False)
        self.assertEqual(result["level"], "user-export")
        levels = [a["level"] for a in result["attempts"]]
        self.assertLess(levels.index("user-export"), levels.index("asr"))
        asr_entry = [a for a in result["attempts"] if a["level"] == "asr"][0]
        self.assertEqual(asr_entry["result"], "skipped")

    def test_need_login_subtitle_surfaced_in_attempts(self):
        def api(url, jar, timeout=20.0, send_cookies=True):
            if "web-interface/view" in url:
                return {"code": 0, "data": {"cid": 123, "title": "虚构视频标题", "duration": 600}}
            if "player/v2" in url:
                return {"code": 0, "data": {"subtitle": {"subtitles": [], "need_login_subtitle": True}}}
            return {"body": []}

        bili_cc.cookies_from_cdp = lambda *a, **k: ({}, "无登录", [])
        bili_cc.api_get = api
        result = bili_cc.fetch_subtitle("BV1fictional", self.out)
        list_entry = [a for a in result["attempts"] if a["level"] == "list"][0]
        self.assertTrue(list_entry["need_login_subtitle"])
        self.assertEqual(list_entry["subtitles"], [])


if __name__ == "__main__":
    unittest.main()