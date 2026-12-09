#!/usr/bin/env python3
"""破万卷 v1.5.1：只读微信 PC 内置浏览器的本机 HTTP 缓存，找回他在微信里打开过的文章与图片。

为什么：微信对公众号分享链接做了「只认微信环境」的校验，普通浏览器和脚本都只拿到
「环境异常/去验证」页；但他在微信里点开过的文章，微信内置浏览器（WeChatAppEx，Chromium
内核）会把网页和图片按标准 Chromium 磁盘缓存格式存在本机。这里只按文件格式读取：
不改微信任何文件、不读聊天数据库、不解密任何东西、不联网、不使用 cookie/token。

缓存格式：Chromium blockfile（index + data_0..3 + f_xxxxxx）。条目在 data_1（256 字节块），
stream 0 = 响应头（pickle），stream 1 = 响应体（可能 gzip/br 压缩，按响应头解压）。
"""

from __future__ import annotations

import gzip
import io
import os
import re
import struct
import zlib
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

BLOCK_HEADER = 8192
BLOCK_SIZES = {2: 256, 3: 1024, 4: 4096}
KEY_OFFSET = 100  # EntryStore：hash…flags、pad[5]、self_hash 之后才是内联 key（实测 WeChatAppEx 版本）
SHARE_ALL = 7  # FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE：微信开着时也能只读打开


def default_cache_dirs(environ: dict | None = None) -> list[Path]:
    env = os.environ if environ is None else environ
    appdata = env.get("APPDATA")
    if not appdata:
        return []
    profiles = Path(appdata) / "Tencent" / "xwechat" / "radium" / "web" / "profiles"
    if not profiles.is_dir():
        return []
    found = [p / "Cache" / "Cache_Data" for p in profiles.iterdir()
             if p.name.startswith(("multitab", "webview")) and (p / "Cache" / "Cache_Data" / "index").is_file()]
    return sorted(found, key=lambda p: (not p.parent.parent.name.startswith("multitab"), p.as_posix()))


def read_shared(path: Path) -> bytes:
    """只读打开（Windows 下带全部共享标志，微信运行中也不会被独占锁挡住）。"""
    if os.name != "nt":
        return Path(path).read_bytes()
    import ctypes
    import msvcrt
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.restype = wintypes.HANDLE
    handle = kernel.CreateFileW(str(path), 0x80000000, SHARE_ALL, None, 3, 0, None)
    if handle == wintypes.HANDLE(-1).value:
        raise OSError(ctypes.get_last_error(), f"无法只读打开 {path}")
    fd = msvcrt.open_osfhandle(handle, os.O_RDONLY)
    with os.fdopen(fd, "rb") as handle_file:
        return handle_file.read()


class BlockCache:
    """Chromium blockfile 缓存的只读视图。"""

    def __init__(self, directory: Path, reader=read_shared):
        self.dir = Path(directory)
        self._reader = reader
        self._files: dict[str, bytes] = {}
        self.entries: dict[str, tuple[list[int], list[int]]] = {}
        self._load_entries()

    def _file(self, name: str) -> bytes:
        if name not in self._files:
            try:
                self._files[name] = self._reader(self.dir / name)
            except OSError:
                self._files[name] = b""
        return self._files[name]

    def _addr(self, addr: int, size: int) -> bytes:
        if not addr & 0x80000000 or size <= 0:
            return b""
        kind = (addr >> 28) & 0x7
        if kind == 0:
            return self._file(f"f_{addr & 0x0FFFFFFF:06x}")[:size]
        block = BLOCK_SIZES.get(kind)
        if not block:
            return b""
        number = (addr >> 16) & 0xFF
        start = addr & 0xFFFF
        offset = BLOCK_HEADER + start * block
        return self._file(f"data_{number}")[offset:offset + size]

    def _load_entries(self) -> None:
        data = self._file("data_1")
        if len(data) <= BLOCK_HEADER:
            return
        for offset in range(BLOCK_HEADER, len(data) - 256 + 1, 256):
            raw = data[offset:offset + 256]
            key_len = struct.unpack_from("<i", raw, 32)[0]
            long_key = struct.unpack_from("<I", raw, 36)[0]
            if key_len <= 0 or key_len > 8192:
                continue
            sizes = list(struct.unpack_from("<4i", raw, 40))
            addrs = list(struct.unpack_from("<4I", raw, 56))
            if long_key:
                key = self._addr(long_key, key_len + 8)
                start = min([i for i in (key.find(b"1/0/"), key.find(b"http"), key.find(b"_dk_")) if i >= 0] or [-1])
                key = key[start:start + key_len] if 0 <= start <= 8 else b""
            else:
                key = data[offset + KEY_OFFSET:offset + KEY_OFFSET + key_len]
            if len(key) != key_len or b"http" not in key:
                continue
            text = key.decode("utf-8", errors="replace")
            url = text.split(" ")[-1]
            url = re.sub(r"^(?:\d+/\d+/)?(?:_dk_)?", "", url)
            if not url.startswith("http"):
                continue
            if any(s < 0 or s > 64 * 1024 * 1024 for s in sizes):
                continue
            self.entries[url] = (sizes, addrs)

    def headers(self, url: str) -> str:
        sizes, addrs = self.entries[url]
        raw = self._addr(addrs[0], sizes[0])
        return raw.decode("latin-1", errors="replace")

    def body(self, url: str) -> bytes:
        sizes, addrs = self.entries[url]
        raw = self._addr(addrs[1], sizes[1])
        encoding = re.search(r"content-encoding:\s*([a-z0-9-]+)", self.headers(url), re.IGNORECASE)
        return decode_body(raw, encoding.group(1).lower() if encoding else "")


def decode_body(raw: bytes, encoding: str) -> bytes:
    if not raw:
        return raw
    try:
        if encoding == "gzip" or raw[:2] == b"\x1f\x8b":
            return gzip.decompress(raw)
        if encoding == "deflate":
            return zlib.decompress(raw, -zlib.MAX_WBITS)
        if encoding == "br":
            import brotli  # type: ignore
            return brotli.decompress(raw)
    except Exception:
        return raw
    return raw


ARTICLE_KEYS = ("__biz", "mid", "idx", "sn")


def article_identity(url: str) -> tuple[str, ...] | None:
    """公众号文章的身份：__biz+mid+idx+sn（同一篇文章的分享链接与缓存链接参数不同，身份相同）。"""
    parts = urlsplit(url.replace("&amp;", "&"))
    if parts.netloc != "mp.weixin.qq.com" or not parts.path.startswith("/s"):
        return None
    query = parse_qs(parts.query)
    values = tuple((query.get(k) or [""])[0] for k in ARTICLE_KEYS)
    return values if values[0] and values[3] else None


def image_identity(url: str) -> str | None:
    """mmbiz 图片的身份：路径里的图片 ID（缓存里的 wx_fmt/tp 等参数常与正文里不同）。"""
    parts = urlsplit(url.replace("&amp;", "&"))
    if not parts.netloc.endswith("qpic.cn"):
        return None
    segments = [s for s in parts.path.split("/") if s]
    return "/".join(segments[:2]) if len(segments) >= 2 else None


class WeChatCache:
    """把一个或多个缓存目录合起来查。"""

    def __init__(self, directories=None, reader=read_shared):
        self.caches = [BlockCache(d, reader) for d in (directories if directories is not None else default_cache_dirs())]
        self.articles: dict[tuple, list[tuple[BlockCache, str]]] = {}
        self.images: dict[str, list[tuple[BlockCache, str]]] = {}
        for cache in self.caches:
            for url, (sizes, _) in cache.entries.items():
                if sizes[1] <= 0:
                    continue
                ident = article_identity(url)
                if ident:
                    self.articles.setdefault(ident, []).append((cache, url))
                    continue
                image = image_identity(url)
                if image:
                    self.images.setdefault(image, []).append((cache, url))

    def article_html(self, share_url: str) -> tuple[str, str] | None:
        ident = article_identity(share_url)
        best = None
        for cache, url in self.articles.get(ident, []) if ident else []:
            body = cache.body(url)
            if b"js_content" in body or b"cgiDataNew" in body or b"picture_page_info" in body:
                text = body.decode("utf-8", errors="replace")
                if best is None or len(text) > len(best[0]):
                    best = (text, url)
        return best

    def image_bytes(self, image_url: str) -> bytes | None:
        ident = image_identity(image_url)
        best = b""
        for cache, url in self.images.get(ident, []) if ident else []:
            body = cache.body(url)
            if len(body) > len(best):
                best = body
        return best or None


WXGF_MAGIC = b"wxgf"
HEVC_START = b"\x00\x00\x00\x01"


def is_wxgf(data: bytes) -> bool:
    """微信缓存里的图常是 wxgf 容器（内含 HEVC 码流），扩展名照写 jpg/png，看图工具打不开。"""
    return bool(data) and data[:4] == WXGF_MAGIC


def decode_wxgf(data: bytes, ffmpeg: str | None, run=None) -> bytes | None:
    """把 wxgf 里的 HEVC 码流交给本机 ffmpeg 解成 PNG（经管道，不落临时文件）；失败返回 None。"""
    if not is_wxgf(data) or not ffmpeg:
        return None
    start = data.find(HEVC_START)
    if start < 0:
        return None
    import subprocess
    run = run or subprocess.run
    try:
        done = run([ffmpeg, "-v", "error", "-f", "hevc", "-i", "pipe:0", "-frames:v", "1",
                    "-f", "image2pipe", "-vcodec", "png", "pipe:1"],
                   input=data[start:], capture_output=True, timeout=60)
    except Exception:
        return None
    out = getattr(done, "stdout", b"") or b""
    return out if out[:8] == b"\x89PNG\r\n\x1a\n" else None


def stats(directories=None) -> dict:
    cache = WeChatCache(directories)
    return {"dirs": [str(c.dir) for c in cache.caches], "entries": sum(len(c.entries) for c in cache.caches),
            "articles": len(cache.articles), "images": len(cache.images)}


if __name__ == "__main__":
    import json
    print(json.dumps(stats(), ensure_ascii=False, indent=2))
