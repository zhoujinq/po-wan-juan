"""第5轮 t53u 测试：日报新格式校验/草稿结构、daily-summary 计数、show-result 文案、--notify 接线。

全部用虚构 zip 与 mock 抽取器，不触网、不弹窗、不重启 Edge、不结束任何进程。
show-result 只跑 -PrintMessage（v1.3.0 三选项文案）；--notify 用 mock 替换 subprocess.run，绝不真弹窗。
"""

import contextlib
import importlib.util
import io
import json
import os
import re
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "po-wan-juan" / "scripts" / "powanjuan.py"
SPEC = importlib.util.spec_from_file_location("powanjuan", SCRIPT)
powanjuan = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(powanjuan)

SHOW_RESULT = ROOT / "po-wan-juan" / "scripts" / "show-result.ps1"
POWERSHELL = (
    Path(os.environ.get("SystemRoot", r"C:\Windows"))
    / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
)

ARTICLE_HTML = (
    "<html><head><title>虚构文章标题</title></head>"
    '<body><div id="js_content"><p>这是虚构正文第一段。</p><p>第二段。</p></div></body></html>'
)

NEW_FORMAT_TEMPLATE = (
    "# 破万卷日报 2026-12-02\n\n## 今日摘要\n\n{body}\n\n---\n\n"
    "## 以下为非正文信息（今日材料 / 统计 / 降级 / 来源 / 路径）\n\n{nonbody}"
)


class FakeFetchArticle:
    def fetch_html(self, url, timeout=30):
        return ARTICLE_HTML

    def parse_article_html(self, html, base_url=""):
        spec = importlib.util.spec_from_file_location(
            "fa_real", ROOT / "po-wan-juan" / "scripts" / "fetch_article.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.parse_article_html(html, base_url)


class FakeBiliCC:
    def fetch_subtitle(self, url, out_dir, **kwargs):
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


class ValidateNewFormatTests(unittest.TestCase):
    """新旧格式校验：≤400 通过、401 失败、空白报错、非正文不计、旧格式兼容。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="pwj-validate-test-")
        self.addCleanup(self.temp.cleanup)
        self.file = Path(self.temp.name) / "daily.md"

    def validate(self, text, limit=400, floor=None):
        self.file.write_text(text, encoding="utf-8")
        output = io.StringIO()
        kwargs = dict(file=str(self.file), limit=limit)
        if floor is not None:
            # v1.9.1：--floor 可调；本类用例按需显式关闭下限，验证的是别的性质。
            kwargs["floor"] = floor
        with contextlib.redirect_stdout(output):
            code = powanjuan.command_validate_daily(SimpleNamespace(**kwargs))
        return code, json.loads(output.getvalue())

    def test_new_format_body_exactly_400_passes(self):
        code, result = self.validate(NEW_FORMAT_TEMPLATE.format(body="字" * 400, nonbody="来源与统计"))
        self.assertEqual(code, 0)
        self.assertTrue(result["ok"])
        self.assertEqual(result["format"], "new")
        self.assertEqual(result["count_non_whitespace"], 400)

    def test_new_format_body_401_fails(self):
        code, result = self.validate(NEW_FORMAT_TEMPLATE.format(body="字" * 401, nonbody=""))
        self.assertEqual(code, 2)
        self.assertFalse(result["ok"])
        self.assertEqual(result["count_non_whitespace"], 401)

    def test_new_format_nonbody_not_counted(self):
        # 本例只验证「非正文不计入字数」：正文故意很短，用 --floor 0 关掉 v1.9.1 的 350 字下限。
        code, result = self.validate(NEW_FORMAT_TEMPLATE.format(
            body="今天建议先看虚构文章。", nonbody="很长" * 500 + "\nhttps://example.com/a\n- 路径"), floor=0)
        self.assertEqual(code, 0)
        self.assertTrue(result["ok"])
        self.assertLess(result["count_non_whitespace"], 30)

    def test_new_format_empty_body_fails(self):
        code, result = self.validate(NEW_FORMAT_TEMPLATE.format(body="   ", nonbody="统计"))
        self.assertEqual(code, 2)
        self.assertFalse(result["ok"])
        self.assertIn("error", result)

    def test_new_format_without_separator_counts_to_eof(self):
        text = "# 破万卷日报 2026-12-02\n\n## 今日摘要\n\n" + "字" * 401
        code, result = self.validate(text)
        self.assertEqual(code, 2)
        self.assertEqual(result["format"], "new")

    def test_legacy_without_separator_still_compatible(self):
        code, result = self.validate("# 2026-11-25 · 日摘\n\n今天没有值得打断你的内容。")
        self.assertEqual(code, 0)
        self.assertEqual(result["format"], "legacy")
        self.assertTrue(result["ok"])

    def test_legacy_with_separator_counts_title_as_before(self):
        title = "# 2026-11-25 · 日摘"
        body = "字" * (400 - len(title.replace(" ", "")))
        code, result = self.validate(title + "\n\n" + body + "\n\n---\n\n## 来源\n- 虚构")
        self.assertEqual(code, 0)
        self.assertEqual(result["format"], "legacy")
        self.assertEqual(result["count_non_whitespace"], 400)
        code, result = self.validate(title + "\n\n" + body + "字\n\n---\n\n## 来源")
        self.assertEqual(code, 2)

    def test_legacy_over_length_still_fails(self):
        code, result = self.validate("字" * 401 + "\n\n---\n\n来源")
        self.assertEqual(code, 2)
        self.assertEqual(result["format"], "legacy")


class DailyPipelineT53uTests(unittest.TestCase):
    """run-daily 草稿新结构＋daily-summary 计数＋--notify 接线（mock，不弹窗）。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="pwj-t53u-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "synthetic-data"
        self.call(powanjuan.command_init, root=str(self.root), timezone="Asia/Shanghai")
        config_file = self.root / "config.json"
        config = json.loads(config_file.read_text(encoding="utf-8"))
        config["archive_dir"] = str(Path(self.temp.name) / "archive-store")
        config_file.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
        self._orig_loader = powanjuan.load_sibling

        def fake_loader(name):
            if name == "fetch_article":
                return FakeFetchArticle()
            if name == "bili_cc":
                return FakeBiliCC()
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

    def make_zip(self, name, md, with_image=True, member="虚构聊天.md"):
        path = Path(self.temp.name) / name
        with zipfile.ZipFile(path, "w") as handle:
            handle.writestr(member, md)
            if with_image:
                handle.writestr("附件/虚构图.jpg", b"\xff\xd8\xff\xd9")
        return str(path)

    def standard_zip(self, name="feed.zip", member="虚构聊天.md"):
        md = (
            "**虚构用户** · 2026-11-28 09:15\n\n"
            "[链接] 虚构文章一 https://example.com/a\n\n"
            "**虚构用户** · 2026-11-28 10:00\n\n"
            "https://www.bilibili.com/video/BV1fictional/\n\n"
            "**虚构用户** · 2026-11-28 11:30\n\n"
            "这是一段虚构随笔。\n\n"
            "[图片] 虚构图.jpg\n\n![[附件/虚构图.jpg]]\n"
        )
        return self.make_zip(name, md, member=member)

    def run_daily(self, zip_path=None, day="2026-11-28", **extra):
        return self.call(
            powanjuan.command_run_daily,
            root=str(self.root), zip=zip_path, date=day,
            budget=1800, item_timeout=90, **extra,
        )

    def summary(self, day="2026-11-28", **extra):
        return self.call(powanjuan.command_daily_summary,
                         root=str(self.root), date=day, **extra)

    def append_items(self, items, day="2026-11-28"):
        path = self.root / "state" / f"items-{day}.jsonl"
        with path.open("a", encoding="utf-8", newline="\n") as handle:
            for item in items:
                handle.write(json.dumps(item, ensure_ascii=False) + "\n")

    # ---- 草稿新结构（第6轮：正文＝占位，材料入非正文） ----

    def test_draft_body_is_placeholder_and_materials_in_nonbody(self):
        code, result = self.run_daily(self.standard_zip())
        self.assertEqual(code, 0)
        text = Path(result["daily"]).read_text(encoding="utf-8")
        self.assertTrue(text.startswith("# 破万卷日报 2026-11-28"))
        self.assertIn("## 今日摘要", text)
        self.assertIn("\n---\n", text)
        self.assertIn(powanjuan.NON_BODY_HEADING, text)
        body, fmt = powanjuan.split_daily_body(text)
        self.assertEqual(fmt, "new")
        # 正文＝一行占位：无书名号、无计数、无“建议精读”，且被 validator 判不合格
        self.assertIn(powanjuan.DAILY_PLACEHOLDER_MARK, body)
        self.assertNotIn("《", body)
        self.assertNotIn("》", body)
        self.assertLessEqual(len(re.sub(r"\s+", "", body)), 400)
        self.assertFalse(result["daily_valid"])
        self.assertTrue(result["draft_is_placeholder"])
        self.assertIn("writing_brief", result)
        self.assertIn("coach-profile.json", result["writing_brief"]["profile_file"])
        # 标题清单/一句话要点/来源/统计/路径都在非正文的「今日材料」等小节
        nonbody = text.split("\n---\n", 1)[1]
        self.assertIn("今日材料", nonbody)
        self.assertIn("- 今日 4 条：", nonbody)
        self.assertNotIn("《虚构文章一》", nonbody)
        self.assertNotIn("https://example.com/a", nonbody)
        self.assertNotIn("https://example.com/a", body)

    def test_draft_without_readable_items_still_placeholder(self):
        md = "**虚构用户** · 2026-11-28 09:15\n\n这是一段虚构随笔。\n"
        code, result = self.run_daily(self.make_zip("note.zip", md, with_image=False))
        self.assertEqual(code, 0)
        text = Path(result["daily"]).read_text(encoding="utf-8")
        body, fmt = powanjuan.split_daily_body(text)
        self.assertEqual(fmt, "new")
        self.assertIn(powanjuan.DAILY_PLACEHOLDER_MARK, body)
        self.assertFalse(result["daily_valid"])
        self.assertTrue(result["draft_is_placeholder"])
        # 随笔也进「今日材料」，不丢材料
        nonbody = text.split("\n---\n", 1)[1]
        self.assertIn("今日材料", nonbody)
        self.assertIn("用户原文 1", nonbody)

    def test_summary_body_status_placeholder_then_final(self):
        code, result = self.run_daily(self.standard_zip())
        self.assertEqual(code, 0)
        code, s = self.summary()
        self.assertEqual(code, 0)
        self.assertEqual(s["body_status"], "placeholder")
        # Agent 撰写定稿后：body_status=final
        daily = Path(result["daily"])
        text = daily.read_text(encoding="utf-8")
        body, _ = powanjuan.split_daily_body(text)
        final_body = ("今天最值得带走的判断：虚构材料里反复出现「先定筛选标准再积累」，"
                      "这对你做 Agent 产品是个提醒——交付判断密度，不是信息密度。"
                      "小动作：给工具写一条长期记忆准入规则。")
        daily.write_text(text.replace(body, final_body), encoding="utf-8")
        code, s = self.summary()
        self.assertEqual(code, 0)
        self.assertEqual(s["body_status"], "final")

    # ---- daily-summary 计数 ----

    def test_summary_counts_only_new_range_and_reports_stale(self):
        self.run_daily(self.standard_zip())
        # 遗留条目：范围外一天＋无时间各一条（模拟此前测试遗留）
        self.append_items([
            {"id": "20261128-901", "type": "link", "carrier": "公众号文章",
             "url": "https://example.com/stale", "message_time": "2026-11-27 08:00",
             "source_file": "遗留.md"},
            {"id": "20261128-902", "type": "link", "carrier": "B站视频",
             "url": "https://example.com/no-time", "message_time": None,
             "source_file": "遗留.md"},
        ])
        code, s = self.summary(agent_seconds=600.0)
        self.assertEqual(code, 0)
        self.assertTrue(s["ok"])
        self.assertEqual(s["range_start"], "2026-11-28 09:15")
        self.assertEqual(s["range_end"], "2026-11-28 11:30")
        self.assertEqual(s["messages_new"], 3)
        self.assertEqual(s["messages_dup"], 0)
        self.assertEqual(s["articles"], 1)
        self.assertEqual(s["videos"], 1)
        self.assertEqual(s["notes"], 1)
        self.assertEqual(s["image_text"], 0)
        self.assertEqual(s["images"], 1)  # 存档 attachments.new
        self.assertEqual(s["excluded_stale"], 2)
        self.assertEqual(s["items_total"], 6)
        self.assertEqual(s["agent_seconds"], 600.0)
        self.assertIsNotNone(s["elapsed_pipeline_seconds"])
        self.assertEqual(s["daily_path"], str(self.root / "daily" / "2026-11-28.md"))
        self.assertTrue(s["archive_files"])
        self.assertTrue(s["archive_files"][0]["name"].startswith("《"))
        # 落盘与打印一致
        on_disk = json.loads(Path(s["summary_path"]).read_text(encoding="utf-8"))
        self.assertEqual(on_disk, s)
        self.assertEqual(Path(s["summary_path"]).name, "summary-2026-11-28.json")

    def test_summary_image_text_carrier_counted(self):
        md = ("**虚构用户** · 2026-11-28 09:15\n\n"
              "https://mp.weixin.qq.com/s?__biz=fake&t=pages/image_detail\n")
        self.run_daily(self.make_zip("img.zip", md, with_image=False))
        code, s = self.summary()
        self.assertEqual(code, 0)
        self.assertEqual(s["image_text"], 1)
        self.assertEqual(s["articles"], 0)
        self.assertEqual(s["excluded_stale"], 0)

    def test_summary_all_duplicate_zip_gives_null_range(self):
        self.run_daily(self.standard_zip())
        # 同内容不同 zip（内部文件名不同→SHA 不同；发送者+时间+内容键相同）：消息级全重复
        code, result = self.run_daily(self.standard_zip(name="feed-again.zip", member="虚构聊天再导出.md"))
        self.assertEqual(code, 0)
        code, s = self.summary()
        self.assertEqual(code, 0)
        self.assertIsNone(s["range_start"])
        self.assertIsNone(s["range_end"])
        self.assertEqual(s["messages_new"], 0)
        self.assertEqual(s["messages_dup"], 3)
        self.assertEqual(s["articles"], 0)
        self.assertEqual(s["videos"], 0)
        self.assertEqual(s["notes"], 0)
        self.assertEqual(s["images"], 0)
        self.assertEqual(s["excluded_stale"], s["items_total"])

    def test_summary_same_zip_rerun_gives_null_range(self):
        zip_path = self.standard_zip()
        self.run_daily(zip_path)
        self.run_daily(zip_path)  # 同 SHA 重跑：存档标「已存在，跳过」
        code, s = self.summary()
        self.assertEqual(code, 0)
        self.assertIsNone(s["range_start"])
        self.assertEqual(s["messages_new"], 0)
        self.assertEqual(s["excluded_stale"], s["items_total"])

    def test_summary_without_agent_seconds_is_null(self):
        self.run_daily(self.standard_zip())
        code, s = self.summary()
        self.assertEqual(code, 0)
        self.assertIsNone(s["agent_seconds"])

    # ---- --notify 接线（mock subprocess，绝不真弹窗） ----

    def test_notify_writes_summary_and_invokes_show_result(self):
        calls = []

        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            return SimpleNamespace(returncode=0)

        # Windows 路径（show-result.ps1）：在任意 CI 平台上模拟 win32
        with mock.patch.object(powanjuan.subprocess, "run", side_effect=fake_run), \
                mock.patch.object(powanjuan.sys, "platform", "win32"):
            code, result = self.run_daily(self.standard_zip(), notify=True)
        self.assertEqual(code, 0)
        self.assertEqual(len(calls), 1)
        cmd = calls[0]
        self.assertIn(str(SHOW_RESULT), cmd)
        self.assertIn("-SummaryPath", cmd)
        summary_path = cmd[cmd.index("-SummaryPath") + 1]
        self.assertTrue(Path(summary_path).is_file())
        data = json.loads(Path(summary_path).read_text(encoding="utf-8"))
        self.assertEqual(data["messages_new"], 3)
        log_text = Path(result["log"]).read_text(encoding="utf-8")
        self.assertIn("--notify", log_text)

    def test_notify_default_off_does_not_invoke_powershell(self):
        calls = []
        with mock.patch.object(powanjuan.subprocess, "run",
                               side_effect=lambda *a, **k: calls.append(a)):
            code, result = self.run_daily(self.standard_zip())
        self.assertEqual(code, 0)
        self.assertEqual(calls, [])
        self.assertFalse((self.root / "state" / "summary-2026-11-28.json").exists())


@unittest.skipUnless(os.name == "nt" and POWERSHELL.is_file(), "需要 Windows PowerShell 5.1")
class ShowResultTests(unittest.TestCase):
    """show-result.ps1：只跑 -PrintMessage（不弹窗）＋静态安全守卫。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="pwj-show-result-")
        self.addCleanup(self.temp.cleanup)
        self.summary_file = Path(self.temp.name) / "summary-2026-12-02.json"
        self.summary = {
            "ok": True, "date": "2026-12-02",
            "elapsed_pipeline_seconds": 9.6, "agent_seconds": 754.0,
            "range_start": "2026-12-02 16:16", "range_end": "2026-12-02 22:06",
            "messages_new": 12, "messages_dup": 77,
            "articles": 5, "image_text": 3, "videos": 2, "notes": 2, "images": 4,
            "excluded_stale": 0,
            "daily_path": str(Path(self.temp.name) / "daily" / "2026-12-02.md"),
            "archive_files": [], "summary_path": str(self.summary_file),
        }

    def write_summary(self):
        self.summary_file.write_text(
            json.dumps(self.summary, ensure_ascii=False), encoding="utf-8")

    def print_message(self, *extra):
        self.write_summary()
        completed = subprocess.run(
            [str(POWERSHELL), "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-File", str(SHOW_RESULT), "-SummaryPath", str(self.summary_file),
             "-PrintMessage", *extra],
            capture_output=True, text=True, encoding="utf-8", timeout=90,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        return completed.stdout

    def test_print_message_contains_duration_range_counts_path(self):
        out = self.print_message()
        lines = out.strip().splitlines()
        self.assertEqual(lines[0], "端到端耗时：12 分 34 秒")
        self.assertTrue(lines[1].startswith("分析资料 12 条：文章 5 篇｜"), lines[1])
        self.assertNotIn("脚本", out)
        self.assertIn("时间范围：2026-12-02 16:16 至 2026-12-02 22:06", out)
        self.assertIn("图文 3 条", out)
        self.assertIn("视频 2 个", out)
        self.assertIn("你给自己的随笔 2 条", out)
        self.assertIn("贴图 4 张", out)
        self.assertIn("去重跳过 77 条", out)
        self.assertIn(self.summary["daily_path"], out)
        self.assertIn("请选择：查看今日日报（默认）／打开所在文件夹并复制路径／今天先不看", out)

    def test_print_message_null_range_says_no_new_messages(self):
        self.summary["range_start"] = None
        self.summary["range_end"] = None
        self.summary["messages_new"] = 0
        out = self.print_message()
        self.assertIn("本次无新增消息", out)
        self.assertIn("分析资料 0 条", out)

    def test_print_message_without_agent_seconds(self):
        self.summary["agent_seconds"] = None
        out = self.print_message()
        self.assertIn("端到端耗时：未记录", out)
        self.assertNotIn("脚本", out)

    def test_print_message_placeholder_body_adds_line(self):
        # 第6轮：日报仍是占位时，弹窗加一行「正文待 Agent 撰写」
        self.summary["body_status"] = "placeholder"
        out = self.print_message()
        self.assertIn("正文待 Agent 撰写", out)

    def test_print_message_final_or_legacy_summary_no_placeholder_line(self):
        self.summary["body_status"] = "final"
        out = self.print_message()
        self.assertNotIn("正文待 Agent 撰写", out)
        del self.summary["body_status"]  # 旧摘要无该字段：兼容，不加行
        out = self.print_message()
        self.assertNotIn("正文待 Agent 撰写", out)

    def test_root_date_resolution_and_missing_file_error(self):
        # -Root/-Date 推导路径；文件不存在时明确报错（退出码非 0，不弹窗）
        completed = subprocess.run(
            [str(POWERSHELL), "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-File", str(SHOW_RESULT), "-Root", str(Path(self.temp.name) / "nope"),
             "-Date", "2026-12-02", "-PrintMessage"],
            capture_output=True, text=True, encoding="utf-8", timeout=90,
        )
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("结果摘要不存在", completed.stderr)

    def test_static_guards_no_popup_in_print_mode_and_no_process_kill(self):
        text = SHOW_RESULT.read_text(encoding="utf-8-sig")
        self.assertIn("破万卷·今日结果", text)
        self.assertIn("ShowDialog", text)
        self.assertIn("查看今日日报", text)
        self.assertIn("打开所在文件夹并复制路径", text)
        self.assertIn("今天先不看", text)
        self.assertIn("Start-Process", text)
        self.assertIn("-NoOpen", text)
        self.assertIn("-PrintMessage", text)
        # 不回退到只能两键的 OKCancel 主路径；不设超时自动关
        self.assertNotIn("OKCancel", text)
        self.assertNotRegex(text, r"(?i)auto[-_ ]?close")
        self.assertNotRegex(text, r"\$form\.Timeout|System\.Windows\.Forms\.Timer")
        # 绝不结束进程/重启浏览器
        self.assertNotIn("Stop-Process", text)
        self.assertNotIn("taskkill", text.lower())
        self.assertNotIn("CloseMainWindow", text)

    def test_print_message_keeps_noopen_flag_documented(self):
        text = SHOW_RESULT.read_text(encoding="utf-8-sig")
        self.assertIn("[switch]$NoOpen", text)
        self.assertIn("[switch]$PrintMessage", text)
        self.assertIn("SkipOpen", text)


if __name__ == "__main__":
    unittest.main()