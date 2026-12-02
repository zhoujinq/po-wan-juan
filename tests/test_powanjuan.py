import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "po-wan-juan" / "scripts" / "powanjuan.py"
SPEC = importlib.util.spec_from_file_location("powanjuan", SCRIPT)
powanjuan = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(powanjuan)


class PowanjuanTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="powanjuan-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "synthetic-data"

    def call(self, function, **kwargs):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = function(SimpleNamespace(**kwargs))
        return code, json.loads(output.getvalue())

    def init_root(self):
        return self.call(
            powanjuan.command_init,
            root=str(self.root),
            timezone="Asia/Shanghai",
        )

    def test_init_is_idempotent_and_never_overwrites(self):
        code, first = self.init_root()
        self.assertEqual(code, 0)
        self.assertTrue(first["ok"])
        self_file = self.root / "profile" / "self.md"
        self_file.write_text("# 虚构测试档案\n", encoding="utf-8")
        code, second = self.init_root()
        self.assertEqual(code, 0)
        self.assertTrue(second["already_present"])
        self.assertEqual(self_file.read_text(encoding="utf-8"), "# 虚构测试档案\n")

    def test_ingest_deduplicates_identical_content(self):
        self.init_root()
        args = dict(root=str(self.root), date="2026-11-22", file=None, text="一条虚构测试记录")
        code, first = self.call(powanjuan.command_ingest, **args)
        self.assertEqual(code, 0)
        self.assertFalse(first["duplicate"])
        code, second = self.call(powanjuan.command_ingest, **args)
        self.assertEqual(code, 0)
        self.assertTrue(second["duplicate"])
        inbox = (self.root / "inbox" / "2026-11-22.md").read_text(encoding="utf-8")
        self.assertEqual(inbox.count("一条虚构测试记录"), 1)

    def test_confirm_profile_marks_explicit_confirmation(self):
        self.init_root()
        code, result = self.call(powanjuan.command_confirm_profile, root=str(self.root))
        self.assertEqual(code, 0)
        self.assertTrue(result["profile_confirmed"])
        config = json.loads((self.root / "config.json").read_text(encoding="utf-8"))
        self.assertTrue(config["profile_confirmed"])
        self.assertTrue(config["profile_confirmed_at"])

    def test_iso_week_and_boundaries(self):
        result = powanjuan.week_info(date(2026, 11, 22))
        self.assertEqual(result["label"], "2026-W47")
        self.assertEqual(result["start"], "2026-11-16")
        self.assertEqual(result["end"], "2026-11-22")
        cross_year = powanjuan.week_info(date(2026, 1, 1))
        self.assertEqual(cross_year["label"], "2026-W01")
        self.assertEqual(cross_year["start"], "2025-12-29")

    def test_daily_limit_counts_body_before_separator(self):
        daily = Path(self.temp.name) / "daily.md"
        daily.write_text("字" * 400 + "\n\n---\n\n来源不计入正文", encoding="utf-8")
        code, result = self.call(powanjuan.command_validate_daily, file=str(daily), limit=400)
        self.assertEqual(code, 0)
        self.assertEqual(result["count_non_whitespace"], 400)
        daily.write_text("字" * 401 + "\n\n---\n\n来源", encoding="utf-8")
        code, result = self.call(powanjuan.command_validate_daily, file=str(daily), limit=400)
        self.assertEqual(code, 2)
        self.assertFalse(result["ok"])

    def test_status_reports_initialized_root(self):
        self.init_root()
        code, result = self.call(
            powanjuan.command_status,
            root=str(self.root),
            date="2026-11-22",
        )
        self.assertEqual(code, 0)
        self.assertTrue(result["ok"])
        self.assertEqual(result["week"]["label"], "2026-W47")
        self.assertFalse(result["files"]["daily"]["exists"])

    def test_init_creates_memory_archive_and_no_map_no_cards(self):
        code, result = self.init_root()
        self.assertEqual(code, 0)
        self.assertTrue((self.root / "memory").is_dir())
        self.assertTrue((self.root / "archive").is_dir())
        self.assertFalse((self.root / "cards").exists())
        self.assertFalse((self.root / "profile" / "knowledge-map.md").exists())
        self.assertNotIn("知识地图", result["next"])
        self.assertIn("使用者选定", result["next"])

    def test_init_never_overwrites_edited_profile(self):
        self.init_root()
        self_file = self.root / "profile" / "self.md"
        self_file.write_text("# 虚构测试档案\n", encoding="utf-8")
        code, second = self.init_root()
        self.assertEqual(code, 0)
        self.assertTrue(second["already_present"])
        self.assertEqual(self_file.read_text(encoding="utf-8"), "# 虚构测试档案\n")

    def write_items(self, name, items):
        path = Path(self.temp.name) / name
        path.write_text(
            "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in items),
            encoding="utf-8",
        )
        return str(path)

    def dedupe(self, items, root=None, commit=False, name="items.jsonl"):
        return self.call(
            powanjuan.command_dedupe_items,
            file=self.write_items(name, items),
            root=root,
            commit=commit,
        )

    def test_dedupe_items_flags_same_url_text_and_path(self):
        items = [
            {"id": "W-A01", "type": "article", "url": "https://mp.weixin.qq.com/s/abc?x=1#top"},
            {"id": "W-A02", "type": "article", "url": " https://mp.weixin.qq.com/s/abc?x=1 "},
            {"id": "W-A03", "type": "article", "url": "https://mp.weixin.qq.com/s/other"},
            {"id": "W-N01", "type": "note", "text": "今天 想通\n了 一件事"},
            {"id": "W-N02", "type": "note", "text": "今天想通了一件事"},
            {"id": "W-I01", "type": "image", "path": r"附件\A.jpg"},
            {"id": "W-I02", "type": "image", "path": "附件/a.jpg"},
            {"id": "W-V01", "type": "video", "url": "https://b23.tv/xyz"},
        ]
        code, result = self.dedupe(items)
        self.assertEqual(code, 0)
        self.assertEqual(result["total"], 8)
        self.assertEqual(result["unique_ids"], ["W-A01", "W-A03", "W-N01", "W-I01", "W-V01"])
        self.assertEqual(
            [(item["id"], item["first_id"], item["key_kind"]) for item in result["duplicates"]],
            [("W-A02", "W-A01", "url"), ("W-N02", "W-N01", "text"), ("W-I02", "W-I01", "path")],
        )
        self.assertFalse(result["committed"])

    def test_dedupe_items_without_commit_writes_nothing(self):
        code, result = self.dedupe([{"id": "W-A01", "url": "https://example.com/a"}])
        self.assertEqual(code, 0)
        self.assertIsNone(result["log"])
        self.assertFalse((Path(self.temp.name) / "state").exists())
        self.init_root()
        code, result = self.dedupe([{"id": "W-A01", "url": "https://example.com/a"}], root=str(self.root))
        self.assertEqual(code, 0)
        self.assertFalse(result["committed"])
        self.assertFalse((self.root / "state" / "item-log.jsonl").exists())

    def test_dedupe_items_commit_enables_cross_batch_dedupe(self):
        self.init_root()
        first = [
            {"id": "W-A01", "url": "https://example.com/a"},
            {"id": "W-N01", "text": "虚构随笔"},
        ]
        code, result = self.dedupe(first, root=str(self.root), commit=True)
        self.assertEqual(code, 0)
        self.assertTrue(result["committed"])
        self.assertEqual(result["duplicate_count"], 0)
        second = [
            {"id": "S-L01", "url": "https://EXAMPLE.com/a#section"},
            {"id": "W-N09", "text": "虚构 随笔"},
            {"id": "W-A09", "url": "https://example.com/new"},
        ]
        code, result = self.dedupe(second, root=str(self.root), commit=True, name="items-2.jsonl")
        self.assertEqual(code, 0)
        self.assertEqual(result["unique_ids"], ["W-A09"])
        self.assertEqual(
            [(item["id"], item["first_id"]) for item in result["duplicates"]],
            [("S-L01", "W-A01"), ("W-N09", "W-N01")],
        )
        log_lines = (self.root / "state" / "item-log.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(log_lines), 3)

    def test_dedupe_items_rejects_invalid_input(self):
        bad = Path(self.temp.name) / "bad.jsonl"
        bad.write_text('{"id": "W-A01"\n', encoding="utf-8")
        code, result = self.call(powanjuan.command_dedupe_items, file=str(bad), root=None, commit=False)
        self.assertEqual(code, 1)
        self.assertFalse(result["ok"])
        missing_id = self.write_items("missing-id.jsonl", [{"url": "https://example.com/a"}])
        code, result = self.call(
            powanjuan.command_dedupe_items, file=missing_id, root=None, commit=False
        )
        self.assertEqual(code, 1)
        self.assertFalse(result["ok"])

    def write_daily(self, body):
        daily = Path(self.temp.name) / "daily.md"
        daily.write_text(body + "\n\n---\n\n## 来源\n- 虚构来源", encoding="utf-8")
        return str(daily)

    def test_validate_daily_only_checks_length_no_forced_sections(self):
        file = self.write_daily("# 2026-11-25 · 日摘\n\n今天没有值得打断你的内容。")
        code, result = self.call(powanjuan.command_validate_daily, file=file, limit=400)
        self.assertEqual(code, 0)
        self.assertTrue(result["ok"])
        self.assertNotIn("missing_sections", result)
        self.assertNotIn("sections", result)

    def test_validate_daily_accepts_plain_short_digest(self):
        file = self.write_daily(
            "# 2026-11-25 · 日摘\n\n"
            "今天投喂的虚构文章里，「Agent 记忆分层」一篇提出：完整知识进记忆、原始产出进档案，人只看 400 字日摘。"
        )
        code, result = self.call(powanjuan.command_validate_daily, file=file, limit=400)
        self.assertEqual(code, 0)
        self.assertTrue(result["ok"])

    def test_validate_daily_rejects_over_length(self):
        file = self.write_daily("字" * 401)
        code, result = self.call(powanjuan.command_validate_daily, file=file, limit=400)
        self.assertEqual(code, 2)
        self.assertFalse(result["ok"])

    def test_init_creates_archive_dir_and_daily_loop_defaults(self):
        code, result = self.init_root()
        self.assertEqual(code, 0)
        self.assertTrue((self.root / "archive").is_dir())
        config = json.loads((self.root / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(config["feed_format"], "zip")
        self.assertFalse(config["daily_loop"]["enabled"])
        self.assertIsNone(config["daily_loop"]["started_at"])
        self.assertEqual(config["daily_loop"]["reminder_time"], "22:00")

    def test_start_daily_requires_initialized_root(self):
        with self.assertRaises(FileNotFoundError):
            self.call(
                powanjuan.command_start_daily,
                root=str(self.root),
                reminder_time="22:00",
                reminder_channel=None,
            )

    def test_start_daily_records_optin_without_installing_reminder(self):
        self.init_root()
        code, result = self.call(
            powanjuan.command_start_daily,
            root=str(self.root),
            reminder_time="22:00",
            reminder_channel=None,
        )
        self.assertEqual(code, 0)
        self.assertTrue(result["ok"])
        self.assertTrue(result["daily_loop"]["enabled"])
        self.assertTrue(result["daily_loop"]["started_at"])
        self.assertFalse(result["reminder_installed"])
        self.assertEqual(list((self.root / "runtime").iterdir()), [])
        config = json.loads((self.root / "config.json").read_text(encoding="utf-8"))
        self.assertTrue(config["daily_loop"]["enabled"])
        first_started = config["daily_loop"]["started_at"]
        code, second = self.call(
            powanjuan.command_start_daily,
            root=str(self.root),
            reminder_time="22:00",
            reminder_channel=None,
        )
        self.assertEqual(code, 0)
        self.assertTrue(second["already_enabled"])
        config2 = json.loads((self.root / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(config2["daily_loop"]["started_at"], first_started)

    def test_start_daily_rejects_invalid_reminder_time(self):
        self.init_root()
        with self.assertRaises(ValueError):
            self.call(
                powanjuan.command_start_daily,
                root=str(self.root),
                reminder_time="25:00",
                reminder_channel=None,
            )

    def test_stop_daily_disables_loop_and_keeps_data(self):
        self.init_root()
        self.call(
            powanjuan.command_ingest,
            root=str(self.root),
            date="2026-11-28",
            file=None,
            text="一条虚构测试记录",
        )
        self.call(
            powanjuan.command_start_daily,
            root=str(self.root),
            reminder_time="22:00",
            reminder_channel=None,
        )
        code, result = self.call(powanjuan.command_stop_daily, root=str(self.root))
        self.assertEqual(code, 0)
        self.assertFalse(result["daily_loop"]["enabled"])
        self.assertTrue(result["daily_loop"]["stopped_at"])
        self.assertTrue((self.root / "inbox" / "2026-11-28.md").exists())
        config = json.loads((self.root / "config.json").read_text(encoding="utf-8"))
        self.assertFalse(config["daily_loop"]["enabled"])

    def test_status_reports_daily_loop(self):
        self.init_root()
        code, result = self.call(
            powanjuan.command_status, root=str(self.root), date="2026-11-28"
        )
        self.assertEqual(code, 0)
        self.assertFalse(result["daily_loop"]["enabled"])
        self.call(
            powanjuan.command_start_daily,
            root=str(self.root),
            reminder_time="22:00",
            reminder_channel=None,
        )
        code, result = self.call(
            powanjuan.command_status, root=str(self.root), date="2026-11-28"
        )
        self.assertTrue(result["daily_loop"]["enabled"])


class IngestZipTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="powanjuan-zip-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "synthetic-data"
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            powanjuan.command_init(SimpleNamespace(root=str(self.root), timezone="Asia/Shanghai"))
        # 第3轮：落盘存档指向临时目录，测试密闭、不触碰真实存档
        config_file = self.root / "config.json"
        config = json.loads(config_file.read_text(encoding="utf-8"))
        config["archive_dir"] = str(Path(self.temp.name) / "archive-store")
        config_file.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")

    def call(self, function, **kwargs):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = function(SimpleNamespace(**kwargs))
        return code, json.loads(output.getvalue())

    def make_zip(self, name, entries):
        path = Path(self.temp.name) / name
        with zipfile.ZipFile(path, "w") as handle:
            for arcname, content in entries.items():
                handle.writestr(arcname, content)
        return str(path)

    def ingest(self, zip_path, day="2026-11-28"):
        return self.call(powanjuan.command_ingest_zip, root=str(self.root), zip=zip_path, date=day)

    def read_items(self, day="2026-11-28"):
        path = self.root / "state" / f"items-{day}.jsonl"
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def test_ingest_zip_archives_extracts_and_parses(self):
        md = (
            '---\ntitle: "虚构聊天"\nmessages: 3\n---\n\n'
            "# 虚构聊天\n\n## 聊天记录\n\n"
            "**虚构用户** · 2026-11-28 09:15\n\n"
            "[链接] 一篇虚构文章 https://mp.weixin.qq.com/s/fictional001\n\n"
            "**虚构用户** · 2026-11-28 10:00\n\n"
            "[图片] 虚构图.jpg\n\n![[附件/虚构图.jpg]]\n\n"
            "**虚构用户** · 2026-11-28 11:30\n\n"
            "这是一段虚构随笔。\n"
        )
        zip_path = self.make_zip("feed.zip", {"虚构聊天.md": md, "附件/虚构图.jpg": b"\xff\xd8\xff\xd9"})
        code, result = self.ingest(zip_path)
        self.assertEqual(code, 0)
        self.assertTrue(result["ok"])
        self.assertFalse(result["duplicate"])
        day_dir = self.root / "inbox" / "2026-11-28"
        self.assertTrue((day_dir / "feed.zip").is_file())
        self.assertTrue((day_dir / "解压" / "附件" / "虚构图.jpg").is_file())
        self.assertEqual(result["sha256"], powanjuan.hashlib.sha256(Path(zip_path).read_bytes()).hexdigest())
        inbox_md = (self.root / "inbox" / "2026-11-28.md").read_text(encoding="utf-8")
        self.assertIn("这是一段虚构随笔。", inbox_md)
        items = self.read_items()
        kinds = {(item["type"], item.get("url") or item.get("path") or item.get("text")) for item in items}
        self.assertIn(("link", "https://mp.weixin.qq.com/s/fictional001"), kinds)
        self.assertIn(("image", "附件/虚构图.jpg"), kinds)
        self.assertIn(("note", "这是一段虚构随笔。"), kinds)
        link = next(item for item in items if item["type"] == "link")
        self.assertEqual(link["title"], "一篇虚构文章")
        self.assertEqual(link["message_time"], "2026-11-28 09:15")
        self.assertEqual(link["carrier"], "公众号文章")
        log = [json.loads(line) for line in (self.root / "state" / "ingest-log.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertTrue(any(entry.get("kind") == "zip" and entry.get("sha256") == result["sha256"] for entry in log))

    def test_ingest_zip_duplicate_zip_is_skipped(self):
        md = "**虚构用户** · 2026-11-28 09:15\n\n[链接] 虚构 https://example.com/a\n"
        zip_path = self.make_zip("feed.zip", {"chat.md": md})
        code, first = self.ingest(zip_path)
        self.assertEqual(code, 0)
        code, second = self.ingest(zip_path)
        self.assertEqual(code, 0)
        self.assertTrue(second["duplicate"])
        self.assertEqual(len(self.read_items()), 1)
        inbox_md = (self.root / "inbox" / "2026-11-28.md").read_text(encoding="utf-8")
        self.assertEqual(inbox_md.count("https://example.com/a"), 1)

    def test_ingest_zip_blocks_zip_slip(self):
        zip_path = self.make_zip("evil.zip", {"../evil.txt": "虚构恶意内容", "ok.md": "正常内容"})
        code, result = self.ingest(zip_path)
        self.assertEqual(code, 0)
        self.assertTrue(result["ok"])
        self.assertIn("../evil.txt", result["skipped"])
        self.assertFalse((self.root / "inbox" / "evil.txt").exists())
        self.assertFalse((Path(self.temp.name) / "evil.txt").exists())
        self.assertTrue((self.root / "inbox" / "2026-11-28" / "解压" / "ok.md").is_file())

    def test_ingest_zip_parses_bare_urls_and_relative_times(self):
        txt = (
            "https://mp.weixin.qq.com/s/aaa\n\n"
            "https://mp.weixin.qq.com/s/bbb\n\n"
            "昨天16:54\n"
            "一段虚构的昨日随笔\n"
        )
        zip_path = self.make_zip("sample.zip", {"记录.txt": txt})
        code, result = self.ingest(zip_path, day="2026-11-27")
        self.assertEqual(code, 0)
        items = self.read_items("2026-11-27")
        links = [item for item in items if item["type"] == "link"]
        notes = [item for item in items if item["type"] == "note"]
        self.assertEqual([item["url"] for item in links], ["https://mp.weixin.qq.com/s/aaa", "https://mp.weixin.qq.com/s/bbb"])
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0]["text"], "一段虚构的昨日随笔")
        self.assertEqual(notes[0]["message_time"], "昨天16:54")

    def test_ingest_zip_registers_unreferenced_attachments(self):
        zip_path = self.make_zip(
            "books.zip",
            {"记录.txt": "https://example.com/article\n", "虚构书.pdf": b"%PDF-1.4 fake", "附件/嵌套.zip": b"PK fake"},
        )
        code, result = self.ingest(zip_path)
        self.assertEqual(code, 0)
        items = self.read_items()
        files = [item for item in items if item["type"] == "file"]
        paths = {item["path"] for item in files}
        self.assertIn("虚构书.pdf", paths)
        self.assertIn("附件/嵌套.zip", paths)
        pdf = next(item for item in files if item["path"] == "虚构书.pdf")
        self.assertEqual(pdf["carrier"], "书PDF")
        nested = next(item for item in files if item["path"] == "附件/嵌套.zip")
        self.assertEqual(nested["carrier"], "嵌套归档")

    def test_ingest_zip_mixed_message_splits_url_and_note(self):
        md = (
            "**虚构用户** · 2026-11-28 01:56\n\n"
            "我不禁思考一个虚构问题。\n\n"
            "【虚构视频标题】 https://www.bilibili.com/video/BV1fictional/?share_source=copy_web\n"
        )
        zip_path = self.make_zip("mixed.zip", {"chat.md": md})
        code, result = self.ingest(zip_path)
        self.assertEqual(code, 0)
        items = self.read_items()
        links = [item for item in items if item["type"] == "link"]
        notes = [item for item in items if item["type"] == "note"]
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0]["carrier"], "B站视频")
        self.assertEqual(links[0]["message_time"], "2026-11-28 01:56")
        self.assertEqual(len(notes), 1)
        self.assertIn("我不禁思考一个虚构问题。", notes[0]["text"])
        self.assertNotIn("bilibili.com", notes[0]["text"])


if __name__ == "__main__":
    unittest.main()
