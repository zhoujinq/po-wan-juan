"""run-daily 流水线测试：幂等、跨天去重、失败隔离、续跑、预算、日志无 cookie。

全部用虚构 zip 与 mock 抽取器，不触网。虚构 cookie 值运行时拼接。
"""

import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "po-wan-juan" / "scripts" / "powanjuan.py"
SPEC = importlib.util.spec_from_file_location("powanjuan", SCRIPT)
powanjuan = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(powanjuan)

FAKE_SESS = "FICTIONAL-" + "SESS" + "DATA-" + "0000000000000000"

ARTICLE_HTML = (
    "<html><head><title>虚构文章标题</title></head>"
    '<body><div id="js_content"><p>这是虚构正文第一段。</p><p>第二段。</p></div></body></html>'
)


class FakeFetchArticle:
    def __init__(self):
        self.calls = []
        self.fail_urls = set()
        self.last_timeout = None

    def fetch_html(self, url, timeout=30):
        self.calls.append(url)
        self.last_timeout = timeout
        if url in self.fail_urls:
            raise OSError("虚构网络故障")
        return ARTICLE_HTML

    def parse_article_html(self, html, base_url=""):
        spec = importlib.util.spec_from_file_location(
            "fa_real", ROOT / "po-wan-juan" / "scripts" / "fetch_article.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.parse_article_html(html, base_url)


class FakeBiliCC:
    def __init__(self):
        self.calls = []

    def fetch_subtitle(self, url, out_dir, **kwargs):
        self.calls.append(url)
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        text_file = out_dir / "fictional-subtitle.txt"
        text_file.write_text("第一句虚构字幕。\n第二句虚构字幕。", encoding="utf-8")
        return {
            "ok": True, "tool": "bili_cc.py(mock)", "bvid": "BV1fictional",
            "title": "虚构B站视频", "cid": 1, "level": "cc", "lan": "zh-CN",
            "chars": 12, "segments_count": 2, "login": True,
            "subtitle_file": str(text_file), "text_file": str(text_file),
            "attempts": [], "error": None,
        }


class RunDailyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="pwj-run-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "synthetic-data"
        self.call(powanjuan.command_init, root=str(self.root), timezone="Asia/Shanghai")
        # 第3轮：落盘存档指向临时目录，测试密闭、不触碰真实存档
        config_file = self.root / "config.json"
        config = json.loads(config_file.read_text(encoding="utf-8"))
        config["archive_dir"] = str(Path(self.temp.name) / "archive-store")
        config_file.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
        self.fa = FakeFetchArticle()
        self.bc = FakeBiliCC()
        self._orig_loader = powanjuan.load_sibling

        def fake_loader(name):
            if name == "fetch_article":
                return self.fa
            if name == "bili_cc":
                return self.bc
            return self._orig_loader(name)

        powanjuan.load_sibling = fake_loader
        self.addCleanup(self._restore)

    def _restore(self):
        powanjuan.load_sibling = self._orig_loader

    def call(self, function, **kwargs):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = function(SimpleNamespace(**kwargs))
        return code, json.loads(output.getvalue())

    def make_zip(self, name, md, with_image=True):
        path = Path(self.temp.name) / name
        with zipfile.ZipFile(path, "w") as handle:
            handle.writestr("虚构聊天.md", md)
            if with_image:
                handle.writestr("附件/虚构图.jpg", b"\xff\xd8\xff\xd9")
        return str(path)

    def run_daily(self, zip_path=None, day="2026-11-28", budget=1800, item_timeout=90, video=True):
        # 这些用例检查 B 站字幕链，按「解析视频」模式跑（v1.5.2 默认不解析视频）
        return self.call(
            powanjuan.command_run_daily,
            root=str(self.root), zip=zip_path, date=day,
            budget=budget, item_timeout=item_timeout, video=video,
        )

    def extracts(self, day="2026-11-28"):
        directory = self.root / "memory" / "extracts" / day
        return {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in directory.glob("*.json")}

    def standard_zip(self):
        md = (
            "**虚构用户** · 2026-11-28 09:15\n\n"
            "[链接] 虚构文章一 https://example.com/a\n\n"
            "**虚构用户** · 2026-11-28 10:00\n\n"
            "https://www.bilibili.com/video/BV1fictional/\n\n"
            "**虚构用户** · 2026-11-28 11:30\n\n"
            "这是一段虚构随笔。\n\n"
            "[图片] 虚构图.jpg\n\n![[附件/虚构图.jpg]]\n"
        )
        return self.make_zip("feed.zip", md)

    def test_full_run_produces_extracts_daily_log_failures(self):
        code, result = self.run_daily(self.standard_zip())
        self.assertEqual(code, 0)
        self.assertTrue(result["ok"])
        self.assertEqual(result["processed"], 4)
        self.assertEqual(result["failed"], 0)
        extracts = self.extracts()
        self.assertEqual(len(extracts), 4)
        statuses = sorted(e["status"] for e in extracts.values())
        self.assertIn("用户原文", statuses)
        self.assertIn("全文已读", statuses)
        self.assertIn("全文已读（UP主CC字幕）", statuses)
        daily = Path(result["daily"])
        self.assertTrue(daily.is_file())
        # 第6轮：无人值守草稿正文为占位，validator 判不合格（保证未定稿不被当成最终日报）
        self.assertFalse(result["daily_valid"])
        self.assertTrue(result["draft_is_placeholder"])
        self.assertIn("writing_brief", result)
        self.assertIn("- 今日 4 条：", daily.read_text(encoding="utf-8"))
        log_text = Path(result["log"]).read_text(encoding="utf-8")
        self.assertIn("预算报告", log_text)
        self.assertIn("run-daily 结束", log_text)
        self.assertNotIn(FAKE_SESS, log_text)
        failures = json.loads(Path(result["failures_file"]).read_text(encoding="utf-8"))
        self.assertEqual(failures["failures"], [])
        self.assertEqual(self.fa.last_timeout, 90)

    def test_rerun_same_zip_is_idempotent(self):
        zip_path = self.standard_zip()
        code, first = self.run_daily(zip_path)
        self.assertEqual(code, 0)
        daily = Path(first["daily"])
        daily_before = daily.read_text(encoding="utf-8")
        extracts_before = self.extracts()
        code, second = self.run_daily(zip_path)
        self.assertEqual(code, 0)
        self.assertEqual(second["processed"], 0)
        self.assertEqual(second["skipped_done"], 4)
        self.assertFalse(second["daily_created"])
        self.assertEqual(daily.read_text(encoding="utf-8"), daily_before)
        self.assertEqual(self.extracts(), extracts_before)
        self.assertEqual(len(self.fa.calls), 1)  # 文章只抓一次
        self.assertEqual(len(self.bc.calls), 1)  # 视频只取一次

    def test_cross_day_dedupe_skips_refetch(self):
        self.run_daily(self.standard_zip())
        md = (
            "**虚构用户** · 2026-11-29 09:00\n\n"
            "https://example.com/a\n\n"
            "**虚构用户** · 2026-11-29 09:05\n\n"
            "https://example.com/new-article\n"
        )
        zip2 = self.make_zip("feed2.zip", md, with_image=False)
        code, result = self.run_daily(zip2, day="2026-11-29")
        self.assertEqual(code, 0)
        self.assertEqual(result["duplicate_cross"], 1)
        extracts = self.extracts("2026-11-29")
        dup = [e for e in extracts.values() if e["status"] == "重复"]
        self.assertEqual(len(dup), 1)
        self.assertTrue(dup[0]["first_id"].startswith("20261128-"))
        self.assertEqual(len(self.fa.calls), 2)  # 旧链接未重抓，只抓新链接
        daily2 = Path(result["daily"]).read_text(encoding="utf-8")
        self.assertNotIn("https://example.com/a\n", daily2.split("---")[0])

    def test_single_failure_isolated_and_retried_on_rerun(self):
        zip_path = self.standard_zip()
        self.fa.fail_urls.add("https://example.com/a")
        code, result = self.run_daily(zip_path)
        self.assertEqual(code, 0)
        self.assertEqual(result["failed"], 1)
        self.assertEqual(result["processed"], 3)
        failures = json.loads(Path(result["failures_file"]).read_text(encoding="utf-8"))
        self.assertEqual(len(failures["failures"]), 1)
        extracts = self.extracts()
        failed = [e for e in extracts.values() if e["status"] == "无法访问"]
        self.assertEqual(len(failed), 1)
        # status 能看到失败清单
        code, status = self.call(powanjuan.command_status, root=str(self.root), date="2026-11-28")
        self.assertEqual(len(status["failures"]["failures"]), 1)
        # 故障排除后重跑：只重试失败条，其余跳过
        self.fa.fail_urls.clear()
        code, retry = self.run_daily(zip_path)
        self.assertEqual(code, 0)
        self.assertEqual(retry["processed"], 1)
        self.assertEqual(retry["failed"], 0)
        self.assertEqual(retry["skipped_done"], 3)
        failures_after = json.loads(Path(retry["failures_file"]).read_text(encoding="utf-8"))
        self.assertEqual(failures_after["failures"], [])

    def test_budget_exhaustion_marks_pending_and_resume_completes(self):
        zip_path = self.standard_zip()
        code, partial = self.run_daily(zip_path, budget=0)
        self.assertEqual(code, 0)
        self.assertEqual(partial["processed"], 0)
        self.assertEqual(partial["pending"], 4)
        self.assertEqual(self.extracts(), {})
        log_text = Path(partial["log"]).read_text(encoding="utf-8")
        self.assertIn("预算用尽", log_text)
        code, resumed = self.run_daily(zip_path)
        self.assertEqual(code, 0)
        self.assertEqual(resumed["processed"], 4)
        self.assertEqual(resumed["pending"], 0)

    def test_resume_only_fills_missing_extracts(self):
        zip_path = self.standard_zip()
        code, first = self.run_daily(zip_path)
        self.assertEqual(code, 0)
        # 模拟中断：删掉一份抽取并清掉其断点记录
        victim = sorted(self.extracts())[0]
        (self.root / "memory" / "extracts" / "2026-11-28" / f"{victim}.json").unlink()
        state_file = self.root / "state" / "run-2026-11-28.json"
        state = json.loads(state_file.read_text(encoding="utf-8"))
        state["items"].pop(victim, None)
        state_file.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        code, resumed = self.run_daily(zip_path)
        self.assertEqual(code, 0)
        self.assertEqual(resumed["processed"], 1)
        self.assertEqual(resumed["skipped_done"], 3)

    def test_doctor_and_migrate_and_status_fields(self):
        code, migrated = self.call(powanjuan.command_migrate_config, root=str(self.root))
        self.assertEqual(code, 0)
        self.assertIn("bili", migrated["added"])
        config = json.loads((self.root / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(config["version"], powanjuan.VERSION)
        self.assertIn("daily_loop", config)
        # 迁移不覆盖已有值
        config["feed_format"] = "text"
        (self.root / "config.json").write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
        self.call(powanjuan.command_migrate_config, root=str(self.root))
        config2 = json.loads((self.root / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(config2["feed_format"], "text")
        self.run_daily(self.standard_zip())
        code, doctor = self.call(powanjuan.command_doctor, root=str(self.root), skip_browser=True)
        self.assertEqual(code, 0)
        self.assertEqual(doctor["version"], powanjuan.VERSION)
        self.assertIn("python", doctor["checks"])
        self.assertIn("yt_dlp", doctor["checks"])
        self.assertIsNotNone(doctor["last_run"])
        self.assertIsNotNone(doctor["failures"])
        code, status = self.call(powanjuan.command_status, root=str(self.root), date="2026-11-28")
        self.assertEqual(status["version"], powanjuan.VERSION)
        self.assertEqual(status["extracts"]["count"], 4)
        self.assertIsNotNone(status["last_run"])


    def test_degraded_bili_item_visible_in_todo_log_extract(self):
        """第2轮：无登录/无端口时该条标「需B站登录/需开启Edge调试端口」，降级链继续且处处可见。"""

        class DegradedBili(FakeBiliCC):
            def fetch_subtitle(self, url, out_dir, **kwargs):
                self.calls.append(url)
                return {
                    "ok": True, "tool": "bili_cc.py(mock)", "bvid": "BV1fictional",
                    "title": "虚构B站视频", "cid": 1, "level": "none", "lan": None,
                    "chars": 0, "segments_count": 0, "login": False,
                    "subtitle_file": None, "text_file": None,
                    "needs_action": "需B站登录/需开启Edge调试端口",
                    "login_path": "none", "attempts": [], "error": None,
                }

        self.bc = DegradedBili()
        zip_path = self.standard_zip()
        code, result = self.run_daily(zip_path)
        self.assertEqual(code, 0)
        self.assertEqual(result["failed"], 0)  # 降级不是失败，流程继续
        self.assertEqual(result["todo"], 1)
        failures = json.loads(Path(result["failures_file"]).read_text(encoding="utf-8"))
        self.assertEqual(failures["failures"], [])
        self.assertEqual(len(failures["todo"]), 1)
        self.assertIn("需B站登录/需开启Edge调试端口", failures["todo"][0]["action"])
        self.assertIn("edge-debug-helper.ps1", failures["todo"][0]["hint"])
        extracts = self.extracts()
        bili = [e for e in extracts.values() if e.get("subtitle_level") == "none"][0]
        self.assertIn("需B站登录/需开启Edge调试端口", bili["status"])
        self.assertEqual(bili["needs_action"], "需B站登录/需开启Edge调试端口")
        self.assertIn("edge-debug-helper.ps1", bili["limits"])
        log_text = Path(result["log"]).read_text(encoding="utf-8")
        self.assertIn("需B站登录/需开启Edge调试端口", log_text)
        self.assertIn("待办", log_text)
        code, status = self.call(powanjuan.command_status, root=str(self.root), date="2026-11-28")
        self.assertEqual(len(status["failures"]["todo"]), 1)
        # 幂等重跑：待办从已落盘抽取重建，不重复处理、不丢失标记
        code, second = self.run_daily(zip_path)
        self.assertEqual(second["processed"], 0)
        self.assertEqual(second["todo"], 1)

    def test_migrate_sets_default_port_9222_for_null(self):
        self.call(powanjuan.command_migrate_config, root=str(self.root))
        config = json.loads((self.root / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(config["bili"]["connect_port"], 9222)
        config["bili"]["connect_port"] = None
        (self.root / "config.json").write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
        code, migrated = self.call(powanjuan.command_migrate_config, root=str(self.root))
        self.assertIn("bili.connect_port", migrated["added"])
        config2 = json.loads((self.root / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(config2["bili"]["connect_port"], 9222)
        # 显式配置的非默认端口不被覆盖
        config2["bili"]["connect_port"] = 9333
        (self.root / "config.json").write_text(json.dumps(config2, ensure_ascii=False), encoding="utf-8")
        self.call(powanjuan.command_migrate_config, root=str(self.root))
        config3 = json.loads((self.root / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(config3["bili"]["connect_port"], 9333)


if __name__ == "__main__":
    unittest.main()