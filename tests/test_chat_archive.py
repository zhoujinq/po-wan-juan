"""第3轮存档单测（t44u＋t46u）：路径输入、消息级去重、重命名、索引、幂等、源只读。

全部用合成虚构聊天数据，绝不使用真实聊天内容做夹具；不触网。
"""

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import tempfile
import unittest
import zipfile
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]


def load_module(name):
    script = ROOT / "po-wan-juan" / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"pwj_{name}", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ca = load_module("chat_archive")
powanjuan = load_module("powanjuan")


def block(sender, time_text, body):
    return f"{sender}\n{time_text}\n{body}"


def minute_text(minute_of_day):
    return f"{minute_of_day // 60:02d}:{minute_of_day % 60:02d}"


def numbered_messages(first, last, day="2026年11月23日", sender="虚构甲"):
    """合成消息：第 first..last 条，每条一分钟，内容互不相同。"""
    blocks = []
    for number in range(first, last + 1):
        minute = number - 1
        blocks.append(block(sender, f"{day} {minute_text(minute)}", f"虚构消息第{number}条"))
    return "\n\n".join(blocks) + "\n"


def snapshot_tree(directory):
    result = {}
    for path in sorted(Path(directory).rglob("*")):
        if path.is_file():
            stat = path.stat()
            result[str(path.relative_to(directory))] = (
                hashlib.sha256(path.read_bytes()).hexdigest(), stat.st_mtime_ns, stat.st_size)
    return result


class ArchiveTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="pwj-archive-test-")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.archive = self.base / "archive-store"
        self.source = self.base / "source"
        self.source.mkdir()

    def make_zip(self, name, entries):
        path = self.source / name
        with zipfile.ZipFile(path, "w") as handle:
            for arcname, content in entries.items():
                handle.writestr(arcname, content)
        return path

    def ingest(self, zip_path, **kwargs):
        return ca.ingest_zip(Path(zip_path), self.archive, **kwargs)

    def chat_files(self):
        directory = self.archive / "聊天记录"
        return sorted(p.name for p in directory.glob("*")) if directory.is_dir() else []

    def call(self, function, **kwargs):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = function(SimpleNamespace(**kwargs))
        return code, json.loads(output.getvalue())

    def init_root(self):
        root = self.base / "synthetic-data"
        self.call(powanjuan.command_init, root=str(root), timezone="Asia/Shanghai")
        config_file = root / "config.json"
        config = json.loads(config_file.read_text(encoding="utf-8"))
        config["archive_dir"] = str(self.archive)
        config_file.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
        return root


class PathInputTests(ArchiveTestCase):
    def test_clean_path_strips_quotes_and_whitespace(self):
        path = self.make_zip("我的 聊天 feed.zip", {"聊天记录.txt": numbered_messages(1, 2)})
        raw = str(path)
        for wrapped in (raw, f'"{raw}"', f"'{raw}'", f"“{raw}”", f"  {raw}  ", f' "{raw}" '):
            self.assertEqual(ca.clean_input_path(wrapped), path)

    def test_missing_path_clear_error(self):
        with self.assertRaises(FileNotFoundError):
            ca.validate_zip_path(self.source / "不存在.zip")

    def test_directory_is_not_zip(self):
        with self.assertRaises(ValueError):
            ca.validate_zip_path(self.source)

    def test_wrong_extension_clear_error(self):
        fake = self.source / "记录.txt"
        fake.write_text("虚构内容", encoding="utf-8")
        with self.assertRaises(ValueError):
            ca.validate_zip_path(fake)

    def test_corrupt_zip_clear_error(self):
        fake = self.source / "坏档.zip"
        fake.write_bytes("这不是zip".encode("utf-8"))
        with self.assertRaises(ValueError):
            ca.validate_zip_path(fake)

    def test_ingest_zip_accepts_pasted_quoted_path_with_spaces(self):
        root = self.init_root()
        path = self.make_zip("聊天记录 20261123.zip", {"聊天记录.txt": numbered_messages(1, 3)})
        code, result = self.call(powanjuan.command_ingest_zip, root=str(root),
                                 zip=f'"{path}"', date="2026-11-23")
        self.assertEqual(code, 0)
        self.assertTrue(result["ok"])
        self.assertEqual(result["item_count"], 3)
        self.assertEqual(result["archive"]["new_messages"], 3)

    def test_run_daily_accepts_pasted_path(self):
        root = self.init_root()
        path = self.make_zip("聊天记录_20261123_090000.zip", {"聊天记录.txt": numbered_messages(1, 2)})
        code, result = self.call(powanjuan.command_run_daily, root=str(root), zip=f"'{path}'",
                                 date="2026-11-23", budget=600, item_timeout=30)
        self.assertEqual(code, 0)
        self.assertTrue(result["ok"])
        self.assertEqual(result["processed"], 2)

    def test_default_archive_dir_from_user_file_outside_repo(self):
        local = self.base / "localappdata"
        (local / "PoWanJuan").mkdir(parents=True)
        target = self.base / "默认存档"
        (local / "PoWanJuan" / "archive-dir.txt").write_text(str(target) + "\n", encoding="utf-8")
        original = os.environ.get("LOCALAPPDATA")
        os.environ["LOCALAPPDATA"] = str(local)
        try:
            self.assertEqual(ca.default_archive_dir(), target.resolve())
            self.assertEqual(ca.require_archive_dir(None), target.resolve())
            self.assertEqual(ca.require_archive_dir(str(self.archive)), self.archive.resolve())
        finally:
            if original is None:
                os.environ.pop("LOCALAPPDATA", None)
            else:
                os.environ["LOCALAPPDATA"] = original

    def test_require_archive_dir_unset_clear_error(self):
        original = os.environ.get("LOCALAPPDATA")
        os.environ["LOCALAPPDATA"] = str(self.base / "没有默认文件")
        try:
            with self.assertRaises(ValueError):
                ca.require_archive_dir(None)
        finally:
            if original is None:
                os.environ.pop("LOCALAPPDATA", None)
            else:
                os.environ["LOCALAPPDATA"] = original


class RenameTests(ArchiveTestCase):
    def test_range_name_uses_content_min_max(self):
        txt = (block("虚构甲", "2026年11月20日 14:34", "虚构开头消息") + "\n\n"
               + block("虚构甲", "2026年11月25日 02:24", "虚构结尾消息") + "\n")
        path = self.make_zip("聊天记录_20261125_023648.zip", {"聊天记录.txt": txt})
        record = self.ingest(path)
        self.assertEqual(record["files"][0]["name"], "《2026-11-20 1434~2026-11-25 0224》.txt")
        self.assertEqual(self.chat_files(), ["《2026-11-20 1434~2026-11-25 0224》.txt"])

    def test_multiple_chat_files_named_separately(self):
        path = self.make_zip("多聊天.zip", {
            "聊天A.txt": block("虚构甲", "2026年11月23日 09:00", "虚构A消息") + "\n",
            "聊天B.txt": block("虚构乙", "2026年11月24日 10:15", "虚构B消息") + "\n",
        })
        record = self.ingest(path)
        names = sorted(f["name"] for f in record["files"])
        self.assertEqual(names, ["《2026-11-23 0900~2026-11-23 0900》.txt",
                                 "《2026-11-24 1015~2026-11-24 1015》.txt"])

    def test_same_range_different_content_gets_suffix(self):
        txt1 = block("虚构甲", "2026年11月23日 09:00", "虚构内容一") + "\n"
        txt2 = block("虚构甲", "2026年11月23日 09:00", "虚构内容二") + "\n"
        self.ingest(self.make_zip("甲.zip", {"聊天记录.txt": txt1}))
        record = self.ingest(self.make_zip("乙.zip", {"聊天记录.txt": txt2}))
        self.assertEqual(record["files"][0]["name"], "《2026-11-23 0900~2026-11-23 0900》-2.txt")

    def test_unparsed_file_keeps_original_name_and_marked(self):
        path = self.make_zip("说明.zip", {"说明.txt": "这是一段没有任何时间结构的虚构说明文字。\n"})
        record = self.ingest(path)
        meta = record["files"][0]
        self.assertEqual(meta["name"], "说明.txt")
        self.assertEqual(meta["status"], "时间未解析")
        self.assertIn("说明.txt", self.chat_files())
        index = (self.archive / "_存档索引.md").read_text(encoding="utf-8")
        self.assertIn("时间未解析", index)

    def test_unparsed_file_dedupe_by_whole_file_hash(self):
        entries = {"说明.txt": "这是一段没有任何时间结构的虚构说明文字。\n"}
        self.ingest(self.make_zip("说明一.zip", entries))
        entries2 = dict(entries, **{"附件/虚构标记.bin": b"fictional-dummy"})
        record = self.ingest(self.make_zip("说明二.zip", entries2))
        self.assertTrue(record["files"][0]["content_exists_skip"])
        self.assertEqual(self.chat_files(), ["说明.txt"])

    def test_year_inferred_from_zip_name_and_marked(self):
        txt = block("虚构甲", "11月25日 02:36", "虚构缺年份消息") + "\n"
        path = self.make_zip("聊天记录_20261125_023648.zip", {"聊天记录.txt": txt})
        record = self.ingest(path)
        meta = record["files"][0]
        self.assertEqual(meta["min"], "2026-11-25 02:36")
        self.assertTrue(meta["year_inferred"])
        self.assertIn("年份经推断", (self.archive / "_存档索引.md").read_text(encoding="utf-8"))

    def test_cross_year_inference(self):
        txt = block("虚构甲", "12月31日 23:50", "虚构跨年消息") + "\n"
        path = self.make_zip("聊天记录_20260102_090000.zip", {"聊天记录.txt": txt})
        record = self.ingest(path)
        self.assertEqual(record["files"][0]["min"], "2025-12-31 23:50")

    def test_supported_time_format_variants(self):
        txt = "\n\n".join([
            block("虚构甲", "2026-11-25 02:36", "虚构格式一"),
            block("虚构甲", "2026/11/25 2:36:50", "虚构格式二"),
            block("虚构甲", "昨天 02:36", "虚构格式三"),
            block("虚构甲", "星期三 09:00", "虚构格式四"),
            "09:15\n虚构格式五（裸时间块首）",
            "**虚构乙** · 2026-11-25 08:00\n\n虚构格式六（md消息头）",
        ]) + "\n"
        path = self.make_zip("聊天记录_20261126_120000.zip", {"聊天记录.txt": txt})
        record = self.ingest(path)
        self.assertEqual(record["new_messages"], 6)
        store = ca.load_key_store(self.archive)
        self.assertTrue(any(v["t"].endswith(":50") for v in store.values()))  # 秒级精度入键

    def test_extension_preserved_for_md(self):
        md = "**虚构甲** · 2026-11-23 09:00\n\n虚构md消息\n"
        path = self.make_zip("md导出.zip", {"聊天记录.md": md})
        record = self.ingest(path)
        self.assertEqual(record["files"][0]["name"], "《2026-11-23 0900~2026-11-23 0900》.md")


class MessageDedupeTests(ArchiveTestCase):
    def test_overlap_exports_only_new_messages_written(self):
        zip1 = self.make_zip("聊天记录_20261123_000000.zip", {"聊天记录.txt": numbered_messages(1, 100)})
        zip2 = self.make_zip("聊天记录_20261124_000000.zip", {"聊天记录.txt": numbered_messages(70, 170)})
        first = self.ingest(zip1)
        second = self.ingest(zip2)
        self.assertEqual(first["new_messages"], 100)
        self.assertEqual(second["new_messages"], 70)
        self.assertEqual(second["duplicate_messages"], 31)
        meta = second["files"][0]
        self.assertEqual(meta["min"], "2026-11-23 01:40")  # 第101条
        self.assertEqual(meta["max"], "2026-11-23 02:49")  # 第170条
        content = (self.archive / "聊天记录" / meta["name"]).read_text(encoding="utf-8")
        self.assertIn("虚构消息第101条", content)
        self.assertIn("虚构消息第170条", content)
        self.assertNotIn("虚构消息第70条", content)
        self.assertNotIn("虚构消息第100条", content)

    def test_same_content_different_time_is_not_duplicate(self):
        txt = (block("虚构甲", "2026年11月23日 09:00", "虚构重复口头禅") + "\n\n"
               + block("虚构甲", "2026年11月23日 10:00", "虚构重复口头禅") + "\n")
        record = self.ingest(self.make_zip("真重复.zip", {"聊天记录.txt": txt}))
        self.assertEqual(record["new_messages"], 2)
        self.assertEqual(record["duplicate_messages"], 0)

    def test_same_minute_same_content_uses_occurrence_ordinal(self):
        same = block("虚构甲", "2026年11月23日 09:00", "虚构同分钟同内容")
        txt = same + "\n\n" + same + "\n"
        first = self.ingest(self.make_zip("两条.zip", {"聊天记录.txt": txt}))
        self.assertEqual(first["new_messages"], 2)  # 出现序号1、2都保留
        second = self.ingest(self.make_zip("再来两条.zip", {
            "聊天记录.txt": txt, "附件/虚构标记.bin": b"fictional-dummy"}))
        self.assertEqual(second["new_messages"], 0)
        self.assertEqual(second["duplicate_messages"], 2)
        self.assertEqual(second["result"], "all duplicate")
        third = self.ingest(self.make_zip("三条.zip", {"聊天记录.txt": txt + "\n" + same + "\n"}))
        self.assertEqual(third["new_messages"], 1)  # 只有序号3是新的
        self.assertEqual(third["duplicate_messages"], 2)

    def test_all_duplicate_export_writes_no_file(self):
        txt = numbered_messages(1, 5)
        self.ingest(self.make_zip("首批.zip", {"聊天记录.txt": txt}))
        before = self.chat_files()
        record = self.ingest(self.make_zip("全重复.zip", {
            "聊天记录.txt": txt, "附件/虚构标记.bin": b"fictional-dummy"}))
        self.assertEqual(record["result"], "all duplicate")
        self.assertEqual(record["new_messages"], 0)
        self.assertEqual(self.chat_files(), before)
        index = (self.archive / "_存档索引.md").read_text(encoding="utf-8")
        self.assertIn("all duplicate", index)

    def test_same_zip_sha_idempotent_skip(self):
        path = self.make_zip("聊天记录_20261123_090000.zip", {"聊天记录.txt": numbered_messages(1, 4)})
        self.ingest(path)
        files_before = self.chat_files()
        keys_before = len(ca.load_key_store(self.archive))
        record = self.ingest(path)
        self.assertEqual(record["result"], "已存在，跳过")
        self.assertEqual(self.chat_files(), files_before)
        self.assertEqual(len(ca.load_key_store(self.archive)), keys_before)
        self.assertIn("已存在，跳过", (self.archive / "_存档索引.md").read_text(encoding="utf-8"))

    def test_attachment_dedupe_by_content_hash_across_export_names(self):
        image = b"\xff\xd8\xff\xd9fictional-image-bytes"
        zip1 = self.make_zip("带图一.zip", {
            "聊天记录.txt": block("虚构甲", "2026年11月23日 09:00", "[图片] 微信图片_202611230900_1.jpg") + "\n",
            "聊天记录内的图片、视频和文件/微信图片_202611230900_1.jpg": image})
        zip2 = self.make_zip("带图二.zip", {
            "聊天记录.txt": block("虚构甲", "2026年11月24日 09:00", "[图片] 微信图片_202611230900_2.jpg") + "\n",
            "聊天记录内的图片、视频和文件/微信图片_202611230900_2.jpg": image})
        first = self.ingest(zip1)
        second = self.ingest(zip2)
        self.assertEqual(first["attachments"], {"new": 1, "dup": 0})
        self.assertEqual(second["attachments"], {"new": 0, "dup": 1})
        self.assertEqual(len(list((self.archive / "附件").glob("*"))), 1)

    def test_attachment_name_collision_different_content(self):
        zip1 = self.make_zip("图甲.zip", {"附件/图.jpg": b"fictional-bytes-A"})
        zip2 = self.make_zip("图乙.zip", {"附件/图.jpg": b"fictional-bytes-B"})
        self.ingest(zip1)
        self.ingest(zip2)
        names = sorted(p.name for p in (self.archive / "附件").glob("*"))
        self.assertEqual(len(names), 2)
        self.assertTrue(any("__" in name for name in names))

    def test_image_message_dedupe_normalizes_export_ordinal(self):
        txt1 = block("虚构甲", "2026年11月23日 09:00", "[图片] 微信图片_202611230900_1.jpg") + "\n"
        txt2 = block("虚构甲", "2026年11月23日 09:00", "[图片] 微信图片_202611230900_3.jpg") + "\n"
        self.ingest(self.make_zip("图序一.zip", {"聊天记录.txt": txt1}))
        record = self.ingest(self.make_zip("图序二.zip", {"聊天记录.txt": txt2}))
        self.assertEqual(record["new_messages"], 0)  # 同消息不同导出序号→重复
        self.assertEqual(record["result"], "all duplicate")

    def test_key_store_and_index_contain_no_chat_body(self):
        self.ingest(self.make_zip("隐私.zip", {"聊天记录.txt": numbered_messages(1, 6)}))
        for name in ("_消息键库.jsonl", "_存档索引.md", "_入档记录.jsonl", "_附件库.jsonl"):
            path = self.archive / name
            if path.exists():
                text = path.read_text(encoding="utf-8")
                self.assertNotIn("虚构消息第", text, f"{name} 泄漏聊天正文")
        for line in (self.archive / "_消息键库.jsonl").read_text(encoding="utf-8").splitlines():
            record = json.loads(line)
            self.assertEqual(set(record), {"k", "t", "n", "z"})

    def test_multi_chat_files_without_sender_use_file_identity(self):
        txt = "2026年11月23日 09:00\n虚构无发送者消息\n"
        record = self.ingest(self.make_zip("双聊天.zip", {"聊天A.txt": txt, "聊天B.txt": txt}))
        self.assertEqual(record["new_messages"], 2)  # 不同聊天标识→各自保留
        self.assertEqual(len(record["files"]), 2)

    def test_source_directory_strictly_read_only(self):
        zips = [
            self.make_zip("聊天记录_20261123_000000.zip", {"聊天记录.txt": numbered_messages(1, 30)}),
            self.make_zip("聊天记录_20261124_000000.zip", {"聊天记录.txt": numbered_messages(20, 50)}),
        ]
        before = snapshot_tree(self.source)
        self.ingest(zips[0])
        ca.backfill(zips, self.archive)
        self.assertEqual(snapshot_tree(self.source), before)  # 不移动不删除不改写

    def test_zip_slip_member_not_archived(self):
        path = self.make_zip("越界.zip", {"../evil.txt": "虚构恶意内容",
                                          "聊天记录.txt": numbered_messages(1, 2)})
        record = self.ingest(path)
        self.assertIn("../evil.txt", record["skipped_unsafe"])
        self.assertFalse((self.base / "evil.txt").exists())

    def test_backfill_sorted_by_name_time_and_idempotent(self):
        zips = [
            self.make_zip("聊天记录_20261125_012801.zip", {"聊天记录.txt": numbered_messages(1, 40)}),
            self.make_zip("聊天记录_20261125_023648.zip", {"聊天记录.txt": numbered_messages(30, 90)}),
            self.make_zip("聊天记录_20261126_221731.zip", {"聊天记录.txt": numbered_messages(80, 120)}),
        ]
        report = self.base / "补录报告.md"
        summary = ca.backfill(list(reversed(zips)), self.archive, report_md=report)
        self.assertEqual([entry["zip"] for entry in summary["per_zip"]],
                         [path.name for path in zips])  # 文件名时间升序
        self.assertEqual(summary["new_messages"], 120)
        self.assertEqual(summary["duplicate_messages"], 22)  # 30..40 共11条 + 80..90 共11条
        self.assertTrue(report.is_file())
        files_before = self.chat_files()
        again = ca.backfill(zips, self.archive)
        self.assertEqual(again["new_messages"], 0)
        self.assertEqual(again["skipped_existing"], 3)
        self.assertEqual(self.chat_files(), files_before)


class IndexTests(ArchiveTestCase):
    def test_merge_intervals_gaps_and_overlap(self):
        intervals = [
            (datetime(2026, 11, 23, 10, 0), datetime(2026, 11, 23, 11, 0)),
            (datetime(2026, 11, 23, 10, 30), datetime(2026, 11, 23, 12, 0)),
            (datetime(2026, 11, 23, 13, 0), datetime(2026, 11, 23, 14, 0)),
        ]
        summary = ca.coverage_summary(intervals)
        self.assertEqual(summary["merged"], [
            (datetime(2026, 11, 23, 10, 0), datetime(2026, 11, 23, 12, 0)),
            (datetime(2026, 11, 23, 13, 0), datetime(2026, 11, 23, 14, 0)),
        ])
        self.assertEqual(summary["overlap_minutes"], 30)
        self.assertEqual(summary["gaps"], [(datetime(2026, 11, 23, 12, 0), datetime(2026, 11, 23, 13, 0))])

    def test_index_shows_merged_coverage_gap_overlap_and_counts(self):
        self.ingest(self.make_zip("早.zip", {"聊天记录.txt": numbered_messages(1, 10)}))
        self.ingest(self.make_zip("晚.zip", {"聊天记录.txt": numbered_messages(60, 70)}))
        # 换发送者→5..12全部是新消息，覆盖区间与「早」重叠5分钟
        self.ingest(self.make_zip("重叠.zip", {"聊天记录.txt": numbered_messages(5, 12, sender="重叠乙")}))
        index = (self.archive / "_存档索引.md").read_text(encoding="utf-8")
        self.assertIn("总覆盖", index)
        self.assertIn("间隙 gap", index)
        self.assertIn("重叠 overlap", index)
        self.assertIn("新增消息", index)
        self.assertIn("跳过重复", index)
        summary = ca.rebuild_index(self.archive)
        self.assertEqual(summary["gaps"], 1)
        self.assertGreater(summary["overlap_minutes"], 0)

    def test_archive_index_command(self):
        self.ingest(self.make_zip("索引.zip", {"聊天记录.txt": numbered_messages(1, 3)}))
        code, result = self.call(powanjuan.command_archive_index, archive_dir=str(self.archive))
        self.assertEqual(code, 0)
        self.assertTrue(result["ok"])
        self.assertEqual(result["files"], 1)


class RunDailyIntegrationTests(ArchiveTestCase):
    def test_items_built_from_new_messages_only(self):
        root = self.init_root()
        zip1 = self.make_zip("日一.zip", {"聊天记录.txt": numbered_messages(1, 10)})
        zip2 = self.make_zip("日二.zip", {"聊天记录.txt": numbered_messages(5, 15)})
        self.call(powanjuan.command_ingest_zip, root=str(root), zip=str(zip1), date="2026-11-23")
        code, result = self.call(powanjuan.command_ingest_zip, root=str(root), zip=str(zip2), date="2026-11-24")
        self.assertEqual(code, 0)
        self.assertEqual(result["item_count"], 5)  # 5..15共11条，重复5..10共6条→只有第11..15条是新的
        items = (root / "state" / "items-2026-11-24.jsonl").read_text(encoding="utf-8")
        self.assertIn("虚构消息第11条", items)
        self.assertNotIn("虚构消息第5条", items)

    def test_all_duplicate_zip_adds_no_items(self):
        root = self.init_root()
        txt = numbered_messages(1, 5)
        zip1 = self.make_zip("首批.zip", {"聊天记录.txt": txt})
        zip2 = self.make_zip("全重复批.zip", {"聊天记录.txt": txt, "附件/虚构标记.bin": b"fictional-dummy"})
        self.call(powanjuan.command_ingest_zip, root=str(root), zip=str(zip1), date="2026-11-23")
        code, result = self.call(powanjuan.command_ingest_zip, root=str(root), zip=str(zip2), date="2026-11-24")
        self.assertEqual(code, 0)
        self.assertEqual(result["archive"]["result"], "all duplicate")
        # 新消息为零；唯一条目是 zip 内未引用附件的文件登记（不是消息）
        self.assertEqual(result["item_count"], 1)
        item = json.loads((root / "state" / "items-2026-11-24.jsonl").read_text(encoding="utf-8").strip())
        self.assertEqual(item["type"], "file")
        self.assertNotIn("虚构消息第", (root / "state" / "items-2026-11-24.jsonl").read_text(encoding="utf-8"))

    def test_no_archive_flag_keeps_legacy_full_text_flow(self):
        root = self.init_root()
        txt = numbered_messages(1, 5)
        zip1 = self.make_zip("首批.zip", {"聊天记录.txt": txt})
        zip2 = self.make_zip("再来.zip", {"聊天记录.txt": txt, "附件/虚构标记.bin": b"fictional-dummy"})
        self.call(powanjuan.command_ingest_zip, root=str(root), zip=str(zip1), date="2026-11-23")
        code, result = self.call(powanjuan.command_ingest_zip, root=str(root), zip=str(zip2),
                                 date="2026-11-24", no_archive=True)
        self.assertEqual(code, 0)
        self.assertEqual(result["item_count"], 6)  # 禁用存档→整份文本拆条（5条消息＋1个附件登记）
        self.assertIsNone(result["archive"])

    def test_archive_zip_command_standalone(self):
        path = self.make_zip("独立.zip", {"聊天记录.txt": numbered_messages(1, 3)})
        code, result = self.call(powanjuan.command_archive_zip, zip=f'"{path}"',
                                 archive_dir=str(self.archive), date=None)
        self.assertEqual(code, 0)
        self.assertEqual(result["new_messages"], 3)
        self.assertTrue((self.archive / "_存档索引.md").is_file())


if __name__ == "__main__":
    unittest.main()