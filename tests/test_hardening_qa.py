import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "po-wan-juan" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import chat_archive  # noqa: E402
import coverage_audit  # noqa: E402
import fetch_article  # noqa: E402
import powanjuan  # noqa: E402
import v2_candidates  # noqa: E402


class FetchArticleHardeningTests(unittest.TestCase):
    def test_picture_page_without_bracket_returns_empty(self):
        html = (
            "<script>var x = {cdn_url: 'https://example.com/should-not-match.jpg'};</script>"
            "<script>var cgiDataNew = {picture_page_info_list: null};</script>"
        )
        self.assertEqual(fetch_article.extract_picture_page_images(html), [])

    def test_rejects_non_http_url_schemes(self):
        with self.assertRaises(ValueError):
            fetch_article.fetch_html("file:///etc/passwd")
        with self.assertRaises(ValueError):
            fetch_article.download_image("file:///etc/passwd", "https://example.com")
        with self.assertRaises(ValueError):
            fetch_article.fetch_html("ftp://example.com/a.html")

    def test_download_images_ignores_malformed_http_prefix(self):
        seen = []

        def fake_dl(url, referer, timeout):
            seen.append(url)
            return b"\x89PNG\r\n\x1a\n" + b"0" * 2000

        with tempfile.TemporaryDirectory() as tmp:
            res = fetch_article.download_images(
                ["httpfoo:bar", "javascript:alert(1)", "https://example.com/ok.png"],
                Path(tmp),
                "https://example.com",
                downloader=fake_dl,
            )
        self.assertEqual(seen, ["https://example.com/ok.png"])
        self.assertEqual(len(res["files"]), 1)


class PowanjuanHardeningTests(unittest.TestCase):
    def test_load_config_handles_utf8_bom_and_rejects_non_dict(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config.json").write_bytes(b"\xef\xbb\xbf" + json.dumps({"timezone": "Asia/Shanghai"}).encode("utf-8"))
            cfg = powanjuan.load_config(root)
            self.assertEqual(cfg["timezone"], "Asia/Shanghai")

            (root / "config.json").write_text("[]", encoding="utf-8")
            with self.assertRaises(ValueError):
                powanjuan.load_config(root)

    def test_read_jsonl_and_load_day_extracts_handle_bom_and_non_dict(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            jsonl = root / "items.jsonl"
            jsonl.write_bytes(
                b"\xef\xbb\xbf"
                + '{"id": "1"}\n[]\nnull\n"str"\n{bad json\n{"id": "2"}\n'.encode("utf-8")
            )
            self.assertEqual(powanjuan.read_jsonl(jsonl), [{"id": "1"}, {"id": "2"}])

            ext_dir = root / "memory" / "extracts" / "2026-12-26"
            ext_dir.mkdir(parents=True)
            (ext_dir / "a.json").write_bytes(b"\xef\xbb\xbf" + json.dumps({"id": "a"}).encode("utf-8"))
            (ext_dir / "b.json").write_text("[]", encoding="utf-8")
            (ext_dir / "c.json").write_text("{broken", encoding="utf-8")
            self.assertEqual(powanjuan.load_day_extracts(root, date(2026, 12, 26)), [{"id": "a"}])

    def test_extract_path_blocks_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for bad_id in ("../escape", "a/b", "a\\b", "..", ""):
                with self.assertRaises(ValueError):
                    powanjuan.extract_path(root, date(2026, 12, 26), bad_id)

    def test_cli_corrupted_zip_returns_clean_json_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "data"
            subprocess.run(
                [sys.executable, str(SCRIPTS / "powanjuan.py"), "init", "--root", str(root)],
                check=True,
                capture_output=True,
                text=True,
            )
            bad_zip = Path(tmp) / "corrupt.zip"
            bad_zip.write_bytes(b"not a real zip")
            proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS / "powanjuan.py"),
                    "ingest-zip",
                    "--root",
                    str(root),
                    "--zip",
                    str(bad_zip),
                    "--date",
                    "2026-12-26",
                    "--allow-other-chat",
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 1)
            payload = json.loads(proc.stdout)
            self.assertFalse(payload["ok"])
            self.assertIn("error", payload)

    def test_gb18030_chat_zip_ingests_cleanly(self):
        chat_text = "·测试用户\n2026年12月26日 10:00\n今天测试中文编码兼容性，没有乱码。\n"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "data"
            archive_dir = Path(tmp) / "archive"
            zpath = Path(tmp) / "聊天记录_20261226.zip"
            with zipfile.ZipFile(zpath, "w") as zf:
                zf.writestr("微信聊天记录.txt", chat_text.encode("gb18030"))

            arch = chat_archive.ingest_zip(zpath, archive_dir, fallback_day=date(2026, 12, 26))
            self.assertEqual(arch["new_messages"], 1)
            saved = list((archive_dir / "聊天记录").glob("*.txt"))
            self.assertEqual(len(saved), 1)
            self.assertIn("中文编码兼容性", saved[0].read_text(encoding="utf-8-sig"))

            subprocess.run(
                [sys.executable, str(SCRIPTS / "powanjuan.py"), "init", "--root", str(root)],
                check=True,
                capture_output=True,
                text=True,
            )
            proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS / "powanjuan.py"),
                    "ingest-zip",
                    "--root",
                    str(root),
                    "--zip",
                    str(zpath),
                    "--date",
                    "2026-12-26",
                    "--no-archive",
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            out = json.loads(proc.stdout)
            self.assertTrue(out["ok"])
            self.assertGreaterEqual(out["item_count"], 1)


class WindowsNewlineCompatibilityTests(unittest.TestCase):
    def test_decoded_text_preserves_previous_universal_newlines(self):
        for enc in ("utf-8", "utf-8-sig", "gb18030"):
            raw = "第一行\r\n第二行\r第三行\n".encode(enc)
            self.assertEqual(powanjuan._decode_text_bytes(raw), "第一行\n第二行\n第三行\n")

    def test_crlf_zip_deduplicates_against_previously_ingested_text(self):
        chat_text = "·测试用户\n2026年12月26日 10:00\n测试 Windows 换行。\n"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "data"
            subprocess.run([sys.executable, str(SCRIPTS / "powanjuan.py"), "init", "--root", str(root)],
                           check=True, capture_output=True)
            powanjuan.append_raw_record(root, date(2026, 12, 26), chat_text, "previous")
            zpath = Path(tmp) / "聊天记录_20261226.zip"
            with zipfile.ZipFile(zpath, "w") as zf:
                zf.writestr("微信聊天记录.txt", chat_text.replace("\n", "\r\n").encode("utf-8"))
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS / "powanjuan.py"), "ingest-zip", "--root", str(root),
                 "--zip", str(zpath), "--date", "2026-12-26", "--no-archive"],
                capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            log = [json.loads(line) for line in (root / "state" / "ingest-log.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
            self.assertEqual(len([x for x in log if x.get("kind") == "text"]), 1)


class ChatArchiveAndAuditHardeningTests(unittest.TestCase):
    def test_chat_archive_jsonl_handles_bom_non_dict_and_bad_n(self):
        with tempfile.TemporaryDirectory() as tmp:
            adir = Path(tmp)
            (adir / "_消息键库.jsonl").write_bytes(
                b"\xef\xbb\xbf"
                + '{"k": "abc", "t": "2026-12-26 10:00", "n": "bad"}\n[]\nnull\n'.encode("utf-8")
            )
            store = chat_archive.load_key_store(adir)
            self.assertEqual(store["abc"]["n"], 1)

    def test_coverage_audit_tolerates_invalid_dates_and_non_dict_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "data"
            (root / "daily").mkdir(parents=True)
            (root / "state").mkdir(parents=True)
            (root / "config.json").write_text("[]", encoding="utf-8")
            (root / "daily" / "2026-02-30.md").write_text("invalid date", encoding="utf-8")
            (root / "daily" / "2026-12-26.md").write_text("ok", encoding="utf-8")
            (root / "state" / "items-2026-12-26.jsonl").write_text("[]\nnull\n", encoding="utf-8")

            self.assertEqual(list(coverage_audit.scan_daily(root / "daily").keys()), [date(2026, 12, 26)])
            covered, counts = coverage_audit.scan_items(root / "state")
            self.assertEqual(dict(covered), {})
            self.assertEqual(dict(counts), {})

            # Invalid 8-digit zip filename in LOCALAPPDATA Ready inbox should not crash
            fake_local = Path(tmp) / "localapp"
            ready_files = fake_local / "WeChatBridge" / "Inbox" / "Ready" / "batch1" / "files"
            ready_files.mkdir(parents=True)
            (ready_files / "export_99999999.zip").write_bytes(b"PK\x05\x06" + b"\x00" * 18)
            old_env = os.environ.get("LOCALAPPDATA")
            os.environ["LOCALAPPDATA"] = str(fake_local)
            try:
                unarchived = coverage_audit.scan_unarchived_ready_zips(root / "archive", date(2026, 12, 1))
            finally:
                if old_env is None:
                    os.environ.pop("LOCALAPPDATA", None)
                else:
                    os.environ["LOCALAPPDATA"] = old_env
            self.assertEqual(len(unarchived), 1)
            self.assertEqual(unarchived[0]["day"], "")

            # Invalid --from returns exit code 2 cleanly
            rc = coverage_audit.main(["--root", str(root), "--from", "2026-02-30", "--to", "2026-12-26"])
            self.assertEqual(rc, 2)

    def test_v2_candidates_rejects_non_dict_judge_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            day = date(2026, 12, 26)
            sha_file = v2_candidates.judge_sha_file(root, day, "abcdef0123456789")
            sha_file.parent.mkdir(parents=True, exist_ok=True)
            sha_file.write_text("[]", encoding="utf-8")
            rec, path = v2_candidates.load_judge_record(root, day, "abcdef0123456789")
            self.assertIsNone(rec)
            self.assertEqual(path, sha_file)


if __name__ == "__main__":
    unittest.main()
