"""v1.4.0：图片自动下载＋看图硬门槛、验证墙/App内页/重复单列不算未读、文字页/图片消息解析、并行抓取。

全部虚构 HTML 与 mock 下载器，不触网；不含任何真实聊天、链接签名或 cookie。
"""

import contextlib
import importlib.util
import io
import json
import re
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
import v16_support  # noqa: E402
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    spec = importlib.util.spec_from_file_location(f"{name}_v140", ROOT / "po-wan-juan" / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


powanjuan = load("powanjuan")
fetch_article = load("fetch_article")

VERIFY_HTML = (
    "<html><head><title></title></head><body><div class='weui-msg'>"
    "<h2>环境异常</h2><p>当前环境异常，完成验证后即可继续访问。</p><a>去验证</a></div></body></html>"
)
TEXT_PAGE_HTML = (
    "<html><head><title></title></head><body><script>var cgiDataNew = {"
    "picture_page_info_list: [ ], text_page_info: { content: '虚构文字页第一段，讲模型的性格差异。\\x0a\\x0a"
    "虚构文字页第二段，举了一个下载表格的例子。' }, short_msg_pic_url: [ ]};</script></body></html>"
)
PICTURE_PAGE_HTML = (
    "<html><head><meta property='og:title' content='虚构图片消息'/>"
    "<meta property='og:description' content='虚构配文：三张图讲完一个故事'/></head><body><script>"
    "var cgiDataNew = { picture_page_info_list: [ { cdn_url: 'https://mmbiz.qpic.cn/fake/p1/0?wx_fmt=jpeg', width: '1' * 1 },"
    " { cdn_url: 'https://mmbiz.qpic.cn/fake/p2/0?wx_fmt=png', width: '1' * 1 } ], cdn_url_235_1: 'https://mmbiz.qpic.cn/fake/cover' };"
    "</script></body></html>"
)
LONG_ARTICLE_HTML = (
    "<html><head><title>虚构长文</title></head><body><div id=\"js_content\">"
    + "<p>" + "虚构长文正文。" * 60 + "</p>"
    + '<p><img data-src="https://mmbiz.qpic.cn/fake/a1/0?wx_fmt=jpeg"/></p>'
    + '<p><img data-src="https://mmbiz.qpic.cn/fake/a2/0?wx_fmt=gif"/></p>'
    + "</div><img src='https://res.wx.qq.com/qrcode.png'/></body></html>"
)
CONTENT_WITH_WORD_HTML = (
    "<html><body><div id=\"js_content\"><p>文章里恰好写到环境异常和去验证几个字，也是正常文章。</p></div></body></html>"
)
DELETED_HTML = "<html><body><div class='weui-msg'><p>该内容已被发布者删除</p></div></body></html>"

JPEG = b"\xff\xd8\xff" + b"0" * 4000
TINY = b"\x89PNG\r\n\x1a\n" + b"0" * 10


class FetchArticleV140Tests(unittest.TestCase):
    def test_text_page_content_regression(self):
        parsed = fetch_article.parse_article_html(TEXT_PAGE_HTML, "https://mp.weixin.qq.com/s/fake")
        self.assertIn("虚构文字页第一段", parsed["text"])
        self.assertIn("\n", parsed["text"])
        self.assertEqual(parsed["page_status"], "ok")

    def test_picture_page_images_and_caption(self):
        parsed = fetch_article.parse_article_html(PICTURE_PAGE_HTML, "https://mp.weixin.qq.com/s/fake")
        self.assertTrue(parsed["picture_page"])
        self.assertEqual(parsed["content_images"], [
            "https://mmbiz.qpic.cn/fake/p1/0?wx_fmt=jpeg", "https://mmbiz.qpic.cn/fake/p2/0?wx_fmt=png"])
        self.assertNotIn("https://mmbiz.qpic.cn/fake/cover", parsed["content_images"])
        self.assertIn("三张图", parsed["text"])

    def test_regular_article_with_picture_list_is_not_picture_page(self):
        html = LONG_ARTICLE_HTML.replace("</body>", "<script>var cgiDataNew = { picture_page_info_list: [ { cdn_url: 'https://mmbiz.qpic.cn/fake/a1/0?wx_fmt=jpeg&from=list' } ] };</script></body>")
        parsed = fetch_article.parse_article_html(html, "https://mp.weixin.qq.com/s/fake")
        self.assertFalse(parsed["picture_page"])
        self.assertEqual(len(parsed["content_images"]), 2)  # 不重复下载同一张图

    def test_content_images_exclude_outside_qrcode(self):
        parsed = fetch_article.parse_article_html(LONG_ARTICLE_HTML, "https://mp.weixin.qq.com/s/fake")
        self.assertEqual(len(parsed["content_images"]), 2)
        self.assertIn("https://res.wx.qq.com/qrcode.png", parsed["images"])
        self.assertNotIn("https://res.wx.qq.com/qrcode.png", parsed["content_images"])

    def test_page_status(self):
        self.assertEqual(fetch_article.page_status(VERIFY_HTML), "verify_wall")
        self.assertEqual(fetch_article.page_status(DELETED_HTML), "deleted")
        self.assertEqual(fetch_article.page_status(CONTENT_WITH_WORD_HTML), "ok")
        self.assertEqual(fetch_article.page_status(LONG_ARTICLE_HTML), "ok")

    def test_download_images_order_small_and_failures(self):
        def fake(url, referer, timeout):
            if "bad" in url:
                raise OSError("虚构失败")
            return TINY if "tiny" in url else JPEG
        with tempfile.TemporaryDirectory() as tmp:
            result = fetch_article.download_images(
                ["http://mmbiz.qpic.cn/a/0?wx_fmt=jpeg", "https://x/tiny.png", "https://x/bad.jpg",
                 "//x/c.png", "https://x/a2.webp", "https://x/a2.webp"],
                Path(tmp), "https://mp.weixin.qq.com/s/fake", max_images=4, downloader=fake)
            names = [Path(f["file"]).name for f in result["files"]]
            self.assertEqual(names, ["img01.jpg", "img04.jpg"])
            self.assertTrue(result["files"][0]["url"].startswith("https://mmbiz"))
            self.assertEqual(result["skipped_small"], 1)
            self.assertEqual(len(result["failed"]), 1)
            self.assertEqual(result["truncated"], 1)

    def test_image_suffix(self):
        self.assertEqual(fetch_article.image_suffix("https://x/0?wx_fmt=png"), ".png")
        self.assertEqual(fetch_article.image_suffix("https://x/0", b"GIF89a"), ".gif")


class ClassifyV140Tests(unittest.TestCase):
    def test_app_inner_page(self):
        self.assertEqual(powanjuan.classify_url(
            "https://think.example-app.com/p/c/x?appId=60000123&appClearTop=false&startMultApp=YES"), "App内页")
        self.assertEqual(powanjuan.classify_url("https://think.klv5qu.com/p/c/fake"), "App内页")
        self.assertEqual(powanjuan.classify_url("https://example.com/a?appid=1"), "网页链接")


class FakeFA:
    """按 URL 返回虚构页面；下载器 mock；记录并发度。"""

    def __init__(self):
        self.pages = {}
        self.calls = []
        self.active = 0
        self.max_active = 0
        self.lock = threading.Lock()
        self.delay = 0.0
        self.wall_once = set()

    def fetch_html(self, url, timeout=30):
        with self.lock:
            self.calls.append(url)
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        try:
            if self.delay:
                time.sleep(self.delay)
            if url in self.wall_once:
                self.wall_once.discard(url)
                return VERIFY_HTML
            return self.pages.get(url, LONG_ARTICLE_HTML)
        finally:
            with self.lock:
                self.active -= 1

    def parse_article_html(self, html, base_url=""):
        return fetch_article.parse_article_html(html, base_url)

    def download_images(self, urls, out_dir, referer, **kwargs):
        return fetch_article.download_images(urls, out_dir, referer, downloader=lambda u, r, t: JPEG, **kwargs)

    def make_contact_sheet(self, files, target):
        return None


STRICT_BODY = v16_support.three_layer_body(["002", "003", "004", "008", "009"])


class PipelineV140Tests(unittest.TestCase):
    DAY = "2026-12-09"

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="pwj-v140-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "synthetic-data"
        self.call(powanjuan.command_init, root=str(self.root), timezone="Asia/Shanghai")
        config_file = self.root / "config.json"
        config = json.loads(config_file.read_text(encoding="utf-8"))
        config["archive_dir"] = str(Path(self.temp.name) / "archive-store")
        config["retry_delay_seconds"] = 0
        config["wechat_cache"] = False  # 测试不读真实的本机微信缓存
        config_file.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
        self.fa = FakeFA()
        self._orig = powanjuan.load_sibling
        powanjuan.load_sibling = lambda name: self.fa if name == "fetch_article" else self._orig(name)
        self.addCleanup(lambda: setattr(powanjuan, "load_sibling", self._orig))

    def call(self, function, **kwargs):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = function(SimpleNamespace(**kwargs))
        return code, json.loads(out.getvalue())

    def make_zip(self, md, images=("虚构贴图.jpg",)):
        path = Path(self.temp.name) / f"feed-{len(md)}.zip"
        with zipfile.ZipFile(path, "w") as handle:
            handle.writestr("虚构聊天.md", md)
            for name in images:
                handle.writestr(f"附件/子目录/{name}", JPEG)
        return str(path)

    def run_daily(self, zip_path=None, **extra):
        return self.call(powanjuan.command_run_daily, root=str(self.root), zip=zip_path, date=self.DAY,
                         budget=extra.pop("budget", 1800), item_timeout=30, **extra)

    def extracts(self):
        return {p.stem[-3:]: json.loads(p.read_text(encoding="utf-8"))
                for p in (self.root / "memory" / "extracts" / self.DAY).glob("*.json")}

    def feed(self):
        self.fa.pages = {
            "https://mp.weixin.qq.com/s?__biz=FAKE&mid=1&idx=1&sn=fake1#wechat_redirect": VERIFY_HTML,
            "https://mp.weixin.qq.com/s/fakeTextPage": TEXT_PAGE_HTML,
            "https://mp.weixin.qq.com/s/fakePicture": PICTURE_PAGE_HTML,
            "https://mp.weixin.qq.com/s/fakeLong": LONG_ARTICLE_HTML,
            "https://mp.weixin.qq.com/s/fakeDeleted": DELETED_HTML,
        }
        md = (
            "**虚构用户** · 2026-12-09 09:00\n\nhttps://mp.weixin.qq.com/s?__biz=FAKE&mid=1&idx=1&sn=fake1#wechat_redirect\n\n"
            "**虚构用户** · 2026-12-09 09:01\n\nhttps://mp.weixin.qq.com/s/fakeTextPage\n\n"
            "**虚构用户** · 2026-12-09 09:02\n\nhttps://mp.weixin.qq.com/s/fakePicture\n\n"
            "**虚构用户** · 2026-12-09 09:03\n\nhttps://mp.weixin.qq.com/s/fakeLong\n\n"
            "**虚构用户** · 2026-12-09 09:04\n\nhttps://think.klv5qu.com/p/c/fake?appId=60000123&startMultApp=YES\n\n"
            "**虚构用户** · 2026-12-09 09:05\n\nhttps://mp.weixin.qq.com/s/fakeLong\n\n"
            "**虚构用户** · 2026-12-09 09:06\n\nhttps://mp.weixin.qq.com/s/fakeDeleted\n\n"
            "**虚构用户** · 2026-12-09 09:07\n\n今天的虚构随笔：先做小再做大。\n\n"
            "**虚构用户** · 2026-12-09 09:08\n\n[图片] 虚构贴图.jpg\n"
        )
        return self.make_zip(md)

    def test_statuses_materials_and_image_gate(self):
        code, result = self.run_daily(self.feed())
        self.assertEqual(code, 0)
        ex = self.extracts()
        self.assertEqual(ex["001"]["status"], "需人工（验证墙）")
        self.assertTrue(ex["001"]["chksm_missing"])
        self.assertFalse(ex["001"]["retryable"])
        self.assertEqual(ex["002"]["status"], "全文已读")  # 文字页
        self.assertEqual(ex["003"]["status"], "待看图")  # 图片消息：逐张
        self.assertEqual(ex["003"]["image_review"], "each")
        self.assertEqual(len(ex["003"]["images"]), 2)
        self.assertTrue(Path(ex["003"]["images"][0]["file"]).is_file())
        self.assertEqual(ex["004"]["status"], "全文已读")  # 长文：整组说明
        self.assertEqual(ex["004"]["image_review"], "batch")
        self.assertEqual(ex["005"]["status"], "需人工（App内页）")
        self.assertEqual(ex["006"]["status"], "重复")
        self.assertEqual(ex["007"]["status"], "内容已删除")
        self.assertEqual(ex["008"]["status"], "用户原文")
        self.assertEqual(ex["009"]["status"], "待看图")  # 贴图在子目录里也能找到
        self.assertTrue(Path(ex["009"]["images"][0]["file"]).is_file())
        self.assertEqual(result["image_pending_items"], 3)
        self.assertEqual(len(result["manual_items"]), 2)

        daily = self.root / "daily" / f"{self.DAY}.md"
        text = daily.read_text(encoding="utf-8")
        unread_line = re.search(r"(?m)^- 未读：(.*)$", text).group(1)
        for sid in ("001", "005", "006", "007", "008", "002"):
            self.assertNotIn(sid, unread_line)
        self.assertIn("003·2张", unread_line)
        self.assertIn("不算未读", text)
        self.assertIn("006（同 004）", text)
        line = powanjuan.materials_section(powanjuan.date(2026, 12, 9), [
            {"id": "20261209-017", "status": "重复", "first_id": "20261203-021"}])
        self.assertIn("017（同 12-03 的 021）", line)
        self.assertIn("https://think.klv5qu.com/p/c/fake", text)

        # 写好正文仍过不了：有图没看
        body = text.split("## 今日摘要", 1)[1].split("---", 1)[0]
        daily.write_text(text.replace(body, "\n\n" + STRICT_BODY + "\n\n"), encoding="utf-8")
        code, fin = self.call(powanjuan.command_finish_daily, root=str(self.root), date=self.DAY, limit=400,
                              agent_seconds=None, archive_dir=None, no_popup=True, give_up=False)
        self.assertEqual(code, 2)
        self.assertIn("image_unviewed", [v["rule"] for v in fin["violations"]])

        # 占位描述被拒
        code, rec = self.call(powanjuan.command_record_view, root=str(self.root), date=self.DAY,
                              id="20261209-003", file="img01.jpg", batch=False, desc="未看", json_file=None)
        self.assertEqual(code, 2)
        # each 模式不接受 batch
        code, rec = self.call(powanjuan.command_record_view, root=str(self.root), date=self.DAY,
                              id="20261209-003", file=None, batch=True, desc="整组随便看看了", json_file=None)
        self.assertEqual(code, 2)
        views = Path(self.temp.name) / "views.json"
        views.write_text(json.dumps([
            {"id": "20261209-003", "file": "img01.jpg", "desc": "虚构画面：一张手绘流程图，写着先做小"},
            {"id": "003", "file": "2", "desc": "虚构画面：第二张是结论页，大字再做大"},
            {"id": "20261209-004", "batch": True, "desc": "虚构配图两张：一张示意图一张动图，与正文一致"},
        ], ensure_ascii=False), encoding="utf-8")
        code, rec = self.call(powanjuan.command_record_view, root=str(self.root), date=self.DAY,
                              id=None, file=None, batch=False, desc=None, json_file=str(views))
        self.assertEqual(code, 0, rec)
        self.assertEqual(rec["remaining_images"], 1)
        code, pv = self.call(powanjuan.command_pending_views, root=str(self.root), date=self.DAY)
        self.assertEqual(pv["items"], 1)
        self.assertEqual(pv["pending"][0]["id"], "20261209-009")
        code, rec = self.call(powanjuan.command_record_view, root=str(self.root), date=self.DAY,
                              id="20261209-009", file="1", batch=False, desc="虚构贴图：一只猫趴在键盘上", json_file=None)
        self.assertEqual(code, 0)
        self.assertEqual(self.extracts()["003"]["status"], "已看画面")
        self.assertEqual(self.extracts()["009"]["status"], "已看画面")

        v16_support.write_notes(powanjuan, self.root, self.DAY)
        v16_support.judge_pass(powanjuan, self.root, self.DAY)
        code, fin = self.call(powanjuan.command_finish_daily, root=str(self.root), date=self.DAY, limit=400,
                              agent_seconds=None, archive_dir=None, no_popup=True, give_up=False)
        self.assertEqual(code, 0, fin)
        final = daily.read_text(encoding="utf-8")
        self.assertIn(STRICT_BODY, final)
        self.assertIn("- 未读：无。", final)
        self.assertNotIn("本草稿由 run-daily 自动生成", final)
        self.assertIn("只能在微信或 App 里看的 2 条", fin["popup"]["message"])
        self.assertIn("已看图 5 张", fin["popup"]["message"])

    def test_rerun_refreshes_materials_keeps_body(self):
        zip_path = self.feed()
        self.run_daily(zip_path)
        daily = self.root / "daily" / f"{self.DAY}.md"
        text = daily.read_text(encoding="utf-8")
        body = text.split("## 今日摘要", 1)[1].split("---", 1)[0]
        tampered = text.replace(body, "\n\n" + STRICT_BODY + "\n\n").replace("- 未读：", "- 未读：手写误标 001；")
        daily.write_text(tampered, encoding="utf-8")
        self.run_daily(zip_path)
        after = daily.read_text(encoding="utf-8")
        self.assertIn(STRICT_BODY, after)
        self.assertNotIn("手写误标", after)

    def test_retryable_wall_with_signature_retried_once(self):
        url = "https://mp.weixin.qq.com/s?__biz=FAKE&mid=2&idx=1&sn=fake2&chksm=fakesig#rd"
        self.fa.wall_once.add(url)
        md = f"**虚构用户** · 2026-12-09 10:00\n\n{url}\n"
        code, result = self.run_daily(self.make_zip(md, images=()))
        self.assertEqual(code, 0)
        self.assertEqual(self.extracts()["001"]["status"], "全文已读")
        self.assertEqual(self.fa.calls.count(url), 2)

    def test_big_batch_runs_in_parallel(self):
        self.fa.delay = 0.05
        md = "".join(f"**虚构用户** · 2026-12-09 11:{i:02d}\n\nhttps://mp.weixin.qq.com/s/fakeBatch{i}\n\n" for i in range(40))
        started = time.monotonic()
        code, result = self.call(powanjuan.command_run_daily, root=str(self.root), zip=self.make_zip(md, images=()),
                                 date=self.DAY, budget=1800, item_timeout=30, workers=8)
        elapsed = time.monotonic() - started
        self.assertEqual(code, 0)
        self.assertEqual(result["processed"], 40)
        self.assertGreater(self.fa.max_active, 1)
        self.assertLess(elapsed, 40 * 0.05)
        self.assertEqual(len(self.extracts()), 40)

    def test_rerun_rechecks_only_walled_items_when_cache_on(self):
        from types import SimpleNamespace
        config_file = self.root / "config.json"
        config = json.loads(config_file.read_text(encoding="utf-8"))
        config["wechat_cache"] = True
        config_file.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
        powanjuan._WECHAT_CACHE["cache"] = SimpleNamespace(article_html=lambda url: None)
        self.addCleanup(powanjuan._WECHAT_CACHE.clear)
        zip_path = self.feed()
        self.run_daily(zip_path)
        walled = sum(1 for e in self.extracts().values() if str(e.get("status", "")).startswith("需人工（验证墙）"))
        self.assertGreater(walled, 0)
        before = len(self.fa.calls)
        self.run_daily(zip_path)
        self.assertEqual(len(self.fa.calls), before + walled)

    def test_force_reextracts(self):
        zip_path = self.feed()
        self.run_daily(zip_path)
        before = len(self.fa.calls)
        code, again = self.run_daily(zip_path)
        self.assertEqual(len(self.fa.calls), before)
        code, forced = self.run_daily(zip_path, force=True)
        self.assertGreater(len(self.fa.calls), before)
        self.assertEqual(forced["skipped_done"], 0)


if __name__ == "__main__":
    unittest.main()
