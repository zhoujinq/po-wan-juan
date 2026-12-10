"""v1.5.0：各类微信消息载体（WeChatBridge txt 格式）的拆条与判定、只认自发自收的导出。

全部虚构文本与 mock，不触网；不含任何真实聊天、链接签名或 cookie。
"""

import contextlib
import importlib.util
import io
import json
import shutil
import sys
import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))


def load(name):
    spec = importlib.util.spec_from_file_location(f"{name}_v150", ROOT / "po-wan-juan" / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


powanjuan = load("powanjuan")

ME = "·虚构用户"


def msg(time, body):
    return f"{ME}\n2026年12月9日 {time}\n{body}\n\n"


CHAT = (
    msg("09:00", "[链接] 虚构文章标题 https://mp.weixin.qq.com/s/fakeShort")
    + msg("09:01", "[链接] 只有标题的分享")
    + msg("09:02", "[小程序] 虚构小程序")
    + msg("09:03", "[视频号] 虚构视频号作品 https://weixin.qq.com/sph/FakeId1")
    + msg("09:04", "[聊天记录]\n\n    ·虚构朋友甲\n    2026年12月8日 20:00\n    别人说的第一句话\n\n"
                   "    ·虚构朋友乙\n    2026年12月8日 20:01\n    别人说的第二句话")
    + msg("09:05", "[握手][玫瑰]")
    + msg("09:06", "[动画表情]")
    + msg("09:07", "[语音]")
    + msg("09:08", "[文件] 虚构讲义.pdf")
    + msg("09:09", "[视频] 虚构录屏.mp4")
    + msg("09:10", "[图片] 虚构贴图.jpg")
    + msg("09:11", "[链接] 虚构纯图帖 https://mp.weixin.qq.com/s?__biz=FAKE&mid=2&idx=1&sn=fake&t=pages/image_detail&scene=1")
    + msg("09:12", "https://search.weixin.qq.com/cgi-bin/newsearchweb/userclientjump?fake=1")
    + msg("09:13", "https://wx.mail.qq.com/fake")
    + msg("09:14", "自己的随笔：先做小再做大。")
)


class ParseCarrierTests(unittest.TestCase):
    def setUp(self):
        self.items = powanjuan.parse_messages(CHAT, "聊天记录.txt")

    def by(self, **kw):
        return [i for i in self.items if all(i.get(k) == v for k, v in kw.items())]

    def test_link_with_title(self):
        link = self.by(url="https://mp.weixin.qq.com/s/fakeShort")[0]
        self.assertEqual(link["title"], "虚构文章标题")
        self.assertEqual(link["carrier"], "公众号文章")

    def test_link_without_url_is_not_a_note(self):
        card = self.by(type="card", carrier="链接（无网址）")
        self.assertEqual(len(card), 1)
        self.assertEqual(card[0]["title"], "只有标题的分享")
        self.assertFalse([i for i in self.items if i["type"] == "note" and "只有标题" in i.get("text", "")])

    def test_mini_program_and_channels(self):
        self.assertEqual(self.by(type="card", carrier="小程序")[0]["title"], "虚构小程序")
        sph = self.by(url="https://weixin.qq.com/sph/FakeId1")[0]
        self.assertEqual(sph["carrier"], "视频号")
        self.assertEqual(sph["title"], "虚构视频号作品")
        self.assertFalse([i for i in self.items if "虚构视频号作品" in i.get("text", "")])

    def test_merged_forward_is_one_item_not_user_notes(self):
        records = self.by(type="chat_record")
        self.assertEqual(len(records), 1)
        self.assertIn("别人说的第一句话", records[0]["text"])
        self.assertIn("别人说的第二句话", records[0]["text"])
        notes = [i.get("text", "") for i in self.items if i["type"] == "note"]
        self.assertFalse(any("别人说的" in t for t in notes))

    def test_stickers_dropped_voice_flagged(self):
        notes = [i.get("text", "") for i in self.items if i["type"] == "note"]
        self.assertEqual(notes, ["自己的随笔：先做小再做大。"])
        self.assertEqual(len(self.by(type="card", carrier="语音")), 1)

    def test_file_video_image_attachments(self):
        paths = {i["path"]: i["carrier"] for i in self.items if i["type"] == "image"}
        self.assertEqual(paths["附件/虚构讲义.pdf"], "书PDF")
        self.assertEqual(paths["附件/虚构录屏.mp4"], "视频文件")
        self.assertEqual(paths["附件/虚构贴图.jpg"], "贴图")

    def test_url_classes(self):
        self.assertEqual(powanjuan.classify_url("https://search.weixin.qq.com/cgi-bin/newsearchweb/userclientjump?x=1"), "微信内页")
        self.assertEqual(powanjuan.classify_url("https://wx.mail.qq.com/fake"), "需登录页")
        self.assertEqual(powanjuan.classify_url("https://www.xiaohongshu.com/explore/fake"), "小红书")
        self.assertEqual(powanjuan.classify_url(
            "https://mp.weixin.qq.com/s?__biz=X&t=pages/image_detail&scene=1"), "公众号图文/纯图")


class SelfChatTests(unittest.TestCase):
    def write(self, folder, name, text):
        path = folder / name
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("聊天记录.txt", text)
        return path

    def test_other_chat_never_auto_selected(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            mine = base / "WeChatBridge/Inbox/Ready/a/files"
            other = base / "WeChatBridge/Inbox/Ready/b/files"
            mine.mkdir(parents=True)
            other.mkdir(parents=True)
            own = self.write(mine, "聊天记录_20261209_220000.zip", CHAT)
            import os
            os.utime(own, (1_000_000, 1_000_000))
            self.write(other, "聊天记录_20261209_230000.zip",
                       "·虚构朋友\n2026年12月9日 19:00\n你好\n\n·虚构用户\n2026年12月9日 19:01\n[握手]\n")
            found = powanjuan.find_today_wechat_zip(date(2026, 12, 9), environ={"LOCALAPPDATA": str(base)})
            self.assertEqual(found, own)

    def test_merged_forward_senders_do_not_count(self):
        self.assertEqual(powanjuan.chat_senders(CHAT), {"虚构用户"})

    def test_ingest_refuses_other_chat(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "data"
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                powanjuan.command_init(SimpleNamespace(root=str(root), timezone="Asia/Shanghai"))
            path = self.write(Path(temp), "other.zip", "·甲\n2026年12月9日 19:00\n你好\n\n·乙\n2026年12月9日 19:01\n好\n")
            with self.assertRaises(ValueError):
                powanjuan.command_ingest_zip(SimpleNamespace(root=str(root), zip=str(path), date="2026-12-09",
                                                             archive_dir=None, no_archive=True))


class ExtractCarrierTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.day = date(2026, 12, 9)
        self.base = self.root / "inbox" / self.day.isoformat() / "解压"
        self.base.mkdir(parents=True)

    def extract(self, item):
        item = {"id": "20261209-001", **item}
        return powanjuan.extract_one_item(self.root, self.day, item, {"_video_parse": True}, 30, None, None)

    def test_cards_are_manual_not_unread(self):
        for carrier, status in (("链接（无网址）", "需人工（导出无网址）"), ("小程序", "需人工（App内页）"),
                                ("语音", "需人工（语音）"), ("位置", "需人工（位置）")):
            out = self.extract({"type": "card", "carrier": carrier, "title": "虚构"})
            self.assertEqual(out["status"], status)
            self.assertTrue(out["needs_manual"])
            self.assertFalse(powanjuan.is_unread(out))

    def test_chat_record_read(self):
        out = self.extract({"type": "chat_record", "carrier": "合并转发聊天记录", "title": "", "text": "甲：你好"})
        self.assertTrue(out["status"].startswith("全文已读"))
        self.assertEqual(out["text"], "甲：你好")

    def test_wechat_inner_and_login_pages(self):
        a = self.extract({"type": "link", "url": "https://search.weixin.qq.com/cgi-bin/newsearchweb/userclientjump?x=1"})
        self.assertEqual(a["status"], "需人工（微信内页）")
        b = self.extract({"type": "link", "url": "https://wx.mail.qq.com/fake"})
        self.assertEqual(b["status"], "需人工（需登录）")

    def test_text_and_epub_files_read(self):
        (self.base / "虚构笔记.txt").write_text("文件里的虚构内容", encoding="utf-8")
        out = self.extract({"type": "image", "carrier": "文件", "path": "附件/虚构笔记.txt"})
        self.assertEqual(out["status"], "全文已读（文本文件）")
        with zipfile.ZipFile(self.base / "虚构书.epub", "w") as zf:
            zf.writestr("OEBPS/ch1.xhtml", "<html><body><h1>第一章</h1><p>虚构的书正文。</p></body></html>")
        out = self.extract({"type": "image", "carrier": "书EPUB", "path": "附件/虚构书.epub"})
        self.assertTrue(out["status"].startswith("全文已读（EPUB"))
        self.assertIn("虚构的书正文", out["text"])

    def test_long_file_is_excerpt_not_unread(self):
        (self.base / "长.txt").write_text("字" * (powanjuan.FILE_TEXT_LIMIT + 10), encoding="utf-8")
        out = self.extract({"type": "image", "carrier": "文件", "path": "附件/长.txt"})
        self.assertTrue(out["status"].startswith("已读节选"))
        self.assertFalse(powanjuan.is_unread(out))

    def test_missing_file_is_unreachable(self):
        out = self.extract({"type": "image", "carrier": "书PDF", "path": "附件/不存在.pdf"})
        self.assertEqual(out["status"], "无法访问")

    @unittest.skipUnless(shutil.which("ffmpeg"), "需要 ffmpeg")
    def test_video_file_frames_for_viewing(self):
        import subprocess
        video = self.base / "虚构录屏.mp4"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=duration=2:size=160x120:rate=5",
                        str(video)], check=True, capture_output=True)
        out = self.extract({"type": "image", "carrier": "视频文件", "path": "附件/虚构录屏.mp4"})
        self.assertEqual(out["status"], "待看图")
        self.assertGreaterEqual(len(out["images"]), 1)
        self.assertTrue(all(Path(i["file"]).is_file() for i in out["images"]))

    def test_video_file_without_ffmpeg_is_manual(self):
        (self.base / "v.mp4").write_bytes(b"fake")
        vt = powanjuan.video_tools()
        original = vt.find_ffmpeg
        vt.find_ffmpeg = lambda config=None, name="ffmpeg", environ=None: None
        try:
            out = self.extract({"type": "image", "carrier": "视频文件", "path": "附件/v.mp4"})
        finally:
            vt.find_ffmpeg = original
        self.assertEqual(out["status"], "需人工（视频文件）")


class PictureLinkGuidanceTests(unittest.TestCase):
    def test_image_detail_wall_never_asks_to_change_forwarding(self):
        class FA:
            def fetch_html(self, url, timeout=30):
                return ("<html><body><div class='weui-msg'><h2>环境异常</h2>"
                        "<p>当前环境异常，完成验证后即可继续访问。</p><a>去验证</a></div></body></html>")

            def parse_article_html(self, html, base_url=""):
                return load("fetch_article").parse_article_html(html, base_url)
        with tempfile.TemporaryDirectory() as temp:
            out = powanjuan.extract_one_item(
                Path(temp), date(2026, 12, 9),
                {"id": "20261209-001", "type": "link",
                 "url": "https://mp.weixin.qq.com/s?__biz=X&mid=1&idx=1&sn=y&t=pages/image_detail&scene=1"},
                {"wechat_cache": False}, 30, FA(), None)
        self.assertEqual(out["status"], "需人工（验证墙）")
        self.assertIn("纯图帖", out["manual_reason"])
        self.assertIn("本机微信缓存", out["limits"])
        for phrase in ("发给自己", "复制链接", "转给自己", "长按保存"):
            self.assertNotIn(phrase, out["limits"])
        self.assertFalse(out["retryable"])


if __name__ == "__main__":
    unittest.main()
