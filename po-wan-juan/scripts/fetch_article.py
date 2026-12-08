#!/usr/bin/env python3
"""公众号/网页轻量抽取：抓取 HTML，提取标题、正文文本与图片链接。

只用 Python 标准库，不安装第三方依赖。供破万卷每日流水线对链接条目做机器可读抽取；
抽取结果（正文/图链）落盘，由 Agent 记忆使用，不生成面向人的逐条交付物。
识图（OCR/视觉）由宿主对下载的图片执行，本脚本只负责取回素材。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)


class ArticleParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title_parts: list[str] = []
        self.in_title = False
        self.og_title = ""
        self.in_content = False
        self.content_depth = 0
        self.skip_depth = 0
        self.text_parts: list[str] = []
        self.images: list[str] = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "title":
            self.in_title = True
        if tag == "meta" and attributes.get("property") == "og:title":
            self.og_title = attributes.get("content", "")
        if tag in ("script", "style"):
            self.skip_depth += 1
        classes = attributes.get("class", "")
        if tag == "div" and ("js_content" in classes or attributes.get("id") == "js_content"):
            self.in_content = True
            self.content_depth = 1
        elif self.in_content and tag == "div":
            self.content_depth += 1
        if tag == "img":
            src = attributes.get("data-src") or attributes.get("src") or ""
            if src and not src.startswith("data:"):
                self.images.append(src)
        if self.in_content and tag in ("p", "br", "section", "h1", "h2", "h3", "h4", "li"):
            self.text_parts.append("\n")

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        if tag in ("script", "style") and self.skip_depth > 0:
            self.skip_depth -= 1
        if self.in_content and tag == "div":
            self.content_depth -= 1
            if self.content_depth <= 0:
                self.in_content = False

    def handle_data(self, data):
        if self.in_title:
            self.title_parts.append(data)
        if self.in_content and self.skip_depth == 0:
            self.text_parts.append(data)


def _unescape_js_string(raw: str) -> str:
    def rep(match: re.Match) -> str:
        if match.group(1) == "x":
            return chr(int(match.group(2), 16))
        char = match.group(3)
        return {"n": "\n", "r": "\r", "t": "\t", "'": "'", '"': '"', "\\": "\\"}.get(char, char)

    return re.sub(r"\\(x)([0-9a-fA-F]{2})|\\(.)", rep, raw)


def extract_wechat_page_content(html: str) -> str:
    """微信「文字页/图片消息页」的正文不在 HTML 正文区，而在 cgiDataNew 的 JS 数据里。

    这类页面（appmsg_type 10002 等）HTML 里没有 js_content 富文本，只有
    text_page_info.content / content_noencode 字符串；不解析就会被误判成「只有标题」。
    """
    patterns = (
        r"text_page_info:\s*\{\s*content:\s*'((?:[^'\\]|\\.)*)'",
        r"content_noencode:\s*'((?:[^'\\]|\\.)*)'",
    )
    for pattern in patterns:
        match = re.search(pattern, html)
        if match:
            text = _unescape_js_string(match.group(1)).strip()
            if len(text) >= 20:
                return text
    return ""


def parse_article_html(html: str, base_url: str = "") -> dict:
    parser = ArticleParser()
    parser.feed(html)
    title = (parser.og_title or "".join(parser.title_parts)).strip()
    text = re.sub(r"[ \t\u00a0]+", " ", "".join(parser.text_parts))
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) < 20:
        fallback = extract_wechat_page_content(html)
        if len(fallback) > len(text):
            text = fallback
    images = [urljoin(base_url, url) for url in dict.fromkeys(parser.images)]
    return {"title": title, "text": text, "images": images}


def fetch_html(url: str, timeout: int = 30) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read()
        charset = response.headers.get_content_charset() or "utf-8"
    return raw.decode(charset, errors="replace")


def download_image(url: str, referer: str, timeout: int = 30) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Referer": referer})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def main() -> int:
    parser = argparse.ArgumentParser(description="公众号/网页轻量抽取（标准库）")
    parser.add_argument("--url", required=True)
    parser.add_argument("--out", required=True, help="输出目录：raw.html / text.txt / images.json")
    parser.add_argument("--images", action="store_true", help="同时下载前若干张图片供宿主识图")
    parser.add_argument("--max-images", type=int, default=6)
    args = parser.parse_args()

    out = Path(args.out).expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)
    try:
        html = fetch_html(args.url)
    except Exception as exc:  # 网络/HTTP 错误如实返回，不假装读过
        print(json.dumps({"ok": False, "url": args.url, "error": str(exc)}, ensure_ascii=False))
        return 1
    (out / "raw.html").write_text(html, encoding="utf-8")
    parsed = parse_article_html(html, args.url)
    (out / "text.txt").write_text(parsed["title"] + "\n\n" + parsed["text"], encoding="utf-8")
    (out / "images.json").write_text(json.dumps(parsed["images"], ensure_ascii=False, indent=2), encoding="utf-8")

    downloaded = []
    if args.images:
        for index, url in enumerate(parsed["images"][: args.max_images], start=1):
            try:
                data = download_image(url, args.url)
            except Exception:
                continue
            suffix = Path(url.split("?")[0]).suffix or ".jpg"
            target = out / f"img{index}{suffix}"
            target.write_bytes(data)
            downloaded.append(str(target))

    print(json.dumps({
        "ok": True,
        "url": args.url,
        "title": parsed["title"],
        "text_chars": len(parsed["text"]),
        "image_count": len(parsed["images"]),
        "downloaded": downloaded,
        "out": str(out),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())