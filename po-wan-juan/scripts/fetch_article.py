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
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse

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
        self.content_images: list[str] = []
        self.og_description = ""

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "title":
            self.in_title = True
        if tag == "meta" and attributes.get("property") == "og:title":
            self.og_title = attributes.get("content", "")
        if tag == "meta" and attributes.get("property") == "og:description":
            self.og_description = attributes.get("content", "")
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
                if self.in_content:
                    self.content_images.append(src)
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


def extract_picture_page_images(html: str) -> list[str]:
    """微信「图片消息」（item_show_type=8 等）的图片不在 <img> 里，而在
    cgiDataNew.picture_page_info_list[].cdn_url；不解析就会被当成「纯图帖无画面」。"""
    start = html.find("picture_page_info_list")
    if start < 0:
        return []
    bracket = html.find("[", start)
    if bracket < 0:
        return []
    depth = 0
    end = start
    opened = False
    for index in range(bracket, min(len(html), start + 400000)):
        char = html[index]
        if char == "[":
            depth += 1
            opened = True
        elif char == "]":
            depth -= 1
            if opened and depth == 0:
                end = index
                break
    block = html[start:end]
    urls = re.findall(r"""(?<![A-Za-z_])cdn_url\s*:\s*['"]([^'"]+)['"]""", block)
    return [_unescape_js_string(url) for url in dict.fromkeys(urls)]


# v1.4.0：页面状态判定。验证墙只识别、不绕过：缺 chksm 签名的分享链接常被微信
# 返回「环境异常 / 去验证」页，正文 0 字 0 图；这类条目先查本机微信缓存（wechat_cache.py），仍没有才标需人工。
VERIFY_WALL_RE = re.compile(r"环境异常")
VERIFY_ACTION_RE = re.compile(r"去验证|完成验证")
DELETED_RE = re.compile(
    r"该内容已被发布者删除|此内容因违规无法查看|此内容被投诉且经审核涉嫌侵权|"
    r"此内容发送失败无法查看|该公众号已迁移|内容已被删除|此内容已被删除"
)


def page_status(html: str) -> str:
    """返回 ok / verify_wall / deleted。有正文区（js_content）时一律视为 ok，避免正文里
    恰好出现「环境异常」字样被误判。"""
    has_content = 'id="js_content"' in html or "id='js_content'" in html
    if not has_content and VERIFY_WALL_RE.search(html) and VERIFY_ACTION_RE.search(html):
        return "verify_wall"
    if not has_content and DELETED_RE.search(html):
        return "deleted"
    return "ok"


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
    picture_images = extract_picture_page_images(html)
    # 新版普通文章也会把正文图放进 picture_page_info_list；只有正文区没有内容（图片消息/纯图帖）时才算图片页，
    # 否则同一张图会以两种 URL 各下载一次。
    rich_text_chars = len(re.sub(r"\s+", "", "".join(parser.text_parts)))
    picture_page = bool(picture_images) and rich_text_chars < 20 and not parser.content_images
    if picture_page and len(text) < 20 and parser.og_description.strip():
        # 图片消息的配文在 og:description（普通文章的 og:description 只是摘要，不用）
        text = parser.og_description.strip()
    extra = picture_images if (picture_page or not parser.content_images) else []
    images = [urljoin(base_url, url) for url in dict.fromkeys(parser.images + extra)]
    content = [urljoin(base_url, url) for url in dict.fromkeys(parser.content_images + extra)]
    return {"title": title, "text": text, "images": images, "content_images": content,
            "picture_page": picture_page, "page_status": page_status(html)}


MAX_HTML_BYTES = 20 * 1024 * 1024
MAX_IMAGE_BYTES = 25 * 1024 * 1024


def _validate_http_url(url: str) -> None:
    scheme = urlparse(str(url or "").strip()).scheme.lower()
    if scheme not in {"http", "https"}:
        raise ValueError(f"仅支持 http/https 链接，拒绝非法协议：{scheme or '空'}")


def fetch_html(url: str, timeout: int = 30) -> str:
    _validate_http_url(url)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read(MAX_HTML_BYTES + 1)
        if len(raw) > MAX_HTML_BYTES:
            raise ValueError(f"网页体积超过上限（{MAX_HTML_BYTES // (1024 * 1024)} MB）")
        charset = response.headers.get_content_charset() or "utf-8"
    try:
        return raw.decode(charset, errors="replace")
    except LookupError:
        return raw.decode("utf-8", errors="replace")


def download_image(url: str, referer: str, timeout: int = 30) -> bytes:
    _validate_http_url(url)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Referer": referer})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read(MAX_IMAGE_BYTES + 1)
        if len(raw) > MAX_IMAGE_BYTES:
            raise ValueError(f"图片体积超过上限（{MAX_IMAGE_BYTES // (1024 * 1024)} MB）")
        return raw


MIN_IMAGE_BYTES = 1500  # 更小的多是分隔线/表情/1px 占位，不算内容图
IMAGE_SUFFIXES = {"jpeg": ".jpg", "jpg": ".jpg", "png": ".png", "gif": ".gif", "webp": ".webp", "bmp": ".bmp"}


def image_suffix(url: str, data: bytes = b"") -> str:
    match = re.search(r"wx_fmt=([a-zA-Z]+)", url)
    if match and match.group(1).lower() in IMAGE_SUFFIXES:
        return IMAGE_SUFFIXES[match.group(1).lower()]
    if data[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if data[:4] == b"GIF8":
        return ".gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    suffix = Path(url.split("?")[0]).suffix.lower()
    return suffix if suffix in IMAGE_SUFFIXES.values() else ".jpg"


def download_images(urls: list[str], out_dir: Path, referer: str, max_images: int = 60,
                    workers: int = 6, timeout: int = 20, downloader=None) -> dict:
    """并行下载图片到 out_dir/imgNN.ext，供宿主逐张看图。返回 {files, failed, skipped_small, truncated}。
    files 按原文顺序排列；失败/过小如实计数，不假装下载过。"""
    downloader = downloader or download_image
    out_dir = Path(out_dir)
    targets = []
    for url in urls:
        if url.startswith("//"):
            url = "https:" + url
        if url.startswith("http://mmbiz.qpic.cn"):
            url = "https://" + url[len("http://"):]
        if url.startswith(("http://", "https://")):
            targets.append(url)
    targets = list(dict.fromkeys(targets))
    truncated = max(0, len(targets) - max_images)
    targets = targets[:max_images]

    def fetch(pair):
        index, url = pair
        try:
            return index, url, downloader(url, referer, timeout), None
        except Exception as exc:  # 单张失败不影响其余
            return index, url, None, f"{type(exc).__name__}"

    results = []
    if targets:
        out_dir.mkdir(parents=True, exist_ok=True)
        with ThreadPoolExecutor(max_workers=max(1, min(workers, len(targets)))) as pool:
            results = list(pool.map(fetch, enumerate(targets, start=1)))
    files, failed, skipped = [], [], 0
    for index, url, data, error in sorted(results, key=lambda r: r[0]):
        if data is None:
            failed.append({"index": index, "url": url, "error": error})
            continue
        if len(data) < MIN_IMAGE_BYTES:
            skipped += 1
            continue
        target = out_dir / f"img{index:02d}{image_suffix(url, data)}"
        target.write_bytes(data)
        files.append({"index": index, "url": url, "file": str(target), "bytes": len(data)})
    return {"files": files, "failed": failed, "skipped_small": skipped, "truncated": truncated}


def make_contact_sheet(files: list[str], target: Path, columns: int = 4, cell: int = 360,
                       per_sheet: int = 12) -> list[str] | None:
    """有 Pillow 时把多张图拼成带文件名的总览图（每页最多 per_sheet 张，便于看清），返回各页路径；
    没有 Pillow 返回 None（逐张看）。target 形如 .../contact-sheet.jpg，多页时为 contact-sheet-01.jpg…"""
    try:
        import warnings
        from PIL import Image, ImageDraw  # type: ignore
        warnings.filterwarnings("ignore", module="PIL")
    except Exception:
        return None
    if not files:
        return None
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    pages = [files[i:i + per_sheet] for i in range(0, len(files), per_sheet)]
    out: list[str] = []
    for number, page in enumerate(pages, start=1):
        rows = (len(page) + columns - 1) // columns
        sheet = Image.new("RGB", (columns * cell, rows * cell), "white")
        draw = ImageDraw.Draw(sheet)
        for position, path in enumerate(page):
            x0, y0 = (position % columns) * cell, (position // columns) * cell
            try:
                with Image.open(path) as image:
                    image = image.convert("RGB")
                    image.thumbnail((cell - 8, cell - 28))
                    sheet.paste(image, (x0 + 4, y0 + 24))
            except Exception:
                pass
            draw.text((x0 + 6, y0 + 4), Path(path).name, fill="red")
        name = target.name if len(pages) == 1 else f"{target.stem}-{number:02d}{target.suffix}"
        page_path = target.with_name(name)
        sheet.save(page_path, "JPEG", quality=80)
        out.append(str(page_path))
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="公众号/网页轻量抽取（标准库）")
    parser.add_argument("--url", required=True)
    parser.add_argument("--out", required=True, help="输出目录：raw.html / text.txt / images.json")
    parser.add_argument("--images", action="store_true", help="同时下载前若干张图片供宿主识图")
    parser.add_argument("--max-images", type=int, default=60)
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
    if args.images and parsed["page_status"] == "ok":
        result = download_images(parsed["content_images"] or parsed["images"], out / "images",
                                 args.url, max_images=args.max_images)
        downloaded = [entry["file"] for entry in result["files"]]

    print(json.dumps({
        "ok": True,
        "url": args.url,
        "title": parsed["title"],
        "text_chars": len(parsed["text"]),
        "image_count": len(parsed["images"]),
        "page_status": parsed["page_status"],
        "downloaded": downloaded,
        "out": str(out),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())