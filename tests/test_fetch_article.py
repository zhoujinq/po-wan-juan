import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "po-wan-juan" / "scripts" / "fetch_article.py"
SPEC = importlib.util.spec_from_file_location("fetch_article", SCRIPT)
fetch_article = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(fetch_article)


class FetchArticleTests(unittest.TestCase):
    def test_parse_extracts_title_body_and_images(self):
        html = (
            "<html><head><title>虚构标题</title>"
            '<meta property="og:title" content="虚构OG标题"/>'
            "<script>var hidden='不应进入正文';</script></head>"
            '<body><div id="js_content" style="visibility: hidden;">'
            "<p>第一段虚构正文。</p>"
            '<div><img data-src="https://mmbiz.qpic.cn/fake/a.jpg"/></div>'
            "<p>第二段虚构正文。</p>"
            "</div>"
            '<img src="https://example.com/outside.jpg"/>'
            "</body></html>"
        )
        result = fetch_article.parse_article_html(html, "https://mp.weixin.qq.com/s/fake")
        self.assertEqual(result["title"], "虚构OG标题")
        self.assertIn("第一段虚构正文。", result["text"])
        self.assertIn("第二段虚构正文。", result["text"])
        self.assertNotIn("不应进入正文", result["text"])
        self.assertIn("https://mmbiz.qpic.cn/fake/a.jpg", result["images"])
        self.assertIn("https://example.com/outside.jpg", result["images"])

    def test_parse_empty_content_returns_empty_text(self):
        result = fetch_article.parse_article_html("<html><head><title>仅标题</title></head><body></body></html>")
        self.assertEqual(result["title"], "仅标题")
        self.assertEqual(result["text"], "")
        self.assertEqual(result["images"], [])


if __name__ == "__main__":
    unittest.main()