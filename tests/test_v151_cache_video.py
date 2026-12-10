"""v1.5.1：本机微信缓存补读（只读）、不让用户改转发习惯、本机视频工具链（ffmpeg / yt-dlp / SenseVoice）。

全部虚构数据与 mock：缓存是测试里现造的 Chromium blockfile 结构；不触网、不读真实微信目录、不跑真实模型。
"""

import gzip
import importlib.util
import struct
import sys
import tempfile
import unittest
import wave
from datetime import date
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "po-wan-juan" / "scripts"


def load(name):
    spec = importlib.util.spec_from_file_location(f"{name}_v151", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


powanjuan = load("powanjuan")
wechat_cache = load("wechat_cache")
video_tools = load("video_tools")
bili_cc = load("bili_cc")
fetch_article = load("fetch_article")

SHARE_URL = ("https://mp.weixin.qq.com/s?__biz=FAKEBIZ&mid=100&idx=1&sn=fakesn"
             "&t=pages/image_detail&scene=1&from_masonry=1")
CACHED_URL = "https://mp.weixin.qq.com/s?__biz=FAKEBIZ&mid=100&idx=1&sn=fakesn&chksm=c0ffee&scene=7"
IMG1 = "https://mmbiz.qpic.cn/mmbiz_jpg/FAKEIMGONE/640?wx_fmt=jpeg"
IMG2 = "https://mmbiz.qpic.cn/mmbiz_jpg/FAKEIMGTWO/640?wx_fmt=jpeg"
ARTICLE_HTML = (
    "<html><head><meta property=\"og:title\" content=\"虚构纯图帖\"></head><body>"
    "<h1 id=\"activity-name\">虚构纯图帖</h1><div id=\"js_content\">"
    + "<p>" + "这是一段虚构的正文，用来测试本机缓存补读。" * 30 + "</p>"
    + f"<img data-src=\"{IMG1}\"><img data-src=\"{IMG2}\"></div></body></html>"
)
FAKE_JPEG = b"\xff\xd8\xff\xe0" + b"0" * 6000 + b"\xff\xd9"
WALL_HTML = ("<html><body><div class='weui-msg'><h2>环境异常</h2>"
             "<p>当前环境异常，完成验证后即可继续访问。</p><a>去验证</a></div></body></html>")


def build_cache(directory: Path, entries: list[tuple[str, bytes, str]]) -> Path:
    """按 Chromium blockfile 布局写一个最小缓存：data_1 放条目，响应头/体放外部 f_ 文件。"""
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "index").write_bytes(b"\0" * 256)
    data1 = bytearray(8192)
    file_no = 1
    for key, body, headers in entries:
        record = bytearray(256)
        full_key = ("1/0/" + key).encode()
        struct.pack_into("<i", record, 32, len(full_key))
        head_raw = headers.encode("latin-1")
        struct.pack_into("<4i", record, 40, len(head_raw), len(body), 0, 0)
        addrs = []
        for blob in (head_raw, body):
            (directory / f"f_{file_no:06x}").write_bytes(blob)
            addrs.append(0x80000000 | file_no)
            file_no += 1
        struct.pack_into("<4I", record, 56, addrs[0], addrs[1], 0, 0)
        record[100:100 + len(full_key)] = full_key
        data1 += record
    (directory / "data_1").write_bytes(bytes(data1))
    return directory


def make_cache(temp: Path, with_second_image: bool = False):
    entries = [
        (CACHED_URL, gzip.compress(ARTICLE_HTML.encode("utf-8")), "HTTP/1.1 200\0content-encoding: gzip\0"),
        ("https://mmbiz.qpic.cn/mmbiz_jpg/FAKEIMGONE/640?wx_fmt=jpeg&tp=webp", FAKE_JPEG, "HTTP/1.1 200\0"),
    ]
    if with_second_image:
        entries.append((IMG2 + "&from=appmsg", FAKE_JPEG, "HTTP/1.1 200\0"))
    build_cache(temp / "Cache_Data", entries)
    return wechat_cache.WeChatCache([temp / "Cache_Data"], reader=lambda p: Path(p).read_bytes())


class WeChatCacheReaderTests(unittest.TestCase):
    def test_finds_same_article_by_identity_and_decodes_gzip(self):
        with tempfile.TemporaryDirectory() as temp:
            cache = make_cache(Path(temp))
            found = cache.article_html(SHARE_URL)
            self.assertIsNotNone(found)
            self.assertIn("js_content", found[0])
            self.assertEqual(found[1], CACHED_URL)
            self.assertEqual(cache.image_bytes(IMG1), FAKE_JPEG)
            self.assertIsNone(cache.image_bytes(IMG2))
            self.assertIsNone(cache.article_html(SHARE_URL.replace("fakesn", "othersn")))

    def test_default_dirs_only_profiles_with_index(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp) / "Tencent" / "xwechat" / "radium" / "web" / "profiles"
            (base / "multitab_x" / "Cache" / "Cache_Data").mkdir(parents=True)
            (base / "multitab_x" / "Cache" / "Cache_Data" / "index").write_bytes(b"\0")
            (base / "other_y" / "Cache" / "Cache_Data").mkdir(parents=True)
            dirs = wechat_cache.default_cache_dirs({"APPDATA": temp})
            self.assertEqual([d.parent.parent.name for d in dirs], ["multitab_x"])

    def test_reader_never_writes(self):
        source = (SCRIPTS / "wechat_cache.py").read_text(encoding="utf-8")
        for forbidden in ("write_bytes", "write_text", "GENERIC_WRITE", "0x40000000", "sqlite", "urlopen", "cookie"):
            if forbidden == "cookie":
                self.assertNotIn("cookies", source.split('"""', 2)[2])
                continue
            self.assertNotIn(forbidden, source)


class WxgfTests(unittest.TestCase):
    PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 6000

    def test_decode_wxgf_pipes_hevc_stream_to_ffmpeg(self):
        seen = {}

        def run(args, input=None, **kwargs):
            seen["args"], seen["input"] = args, input
            return SimpleNamespace(returncode=0, stdout=self.PNG, stderr=b"")
        data = b"wxgf" + b"\x01" * 20 + b"\x00\x00\x00\x01" + b"HEVCDATA"
        self.assertEqual(wechat_cache.decode_wxgf(data, "ffmpeg", run), self.PNG)
        self.assertTrue(seen["input"].startswith(b"\x00\x00\x00\x01"))
        self.assertIn("hevc", seen["args"])
        self.assertIsNone(wechat_cache.decode_wxgf(FAKE_JPEG, "ffmpeg", run))
        self.assertIsNone(wechat_cache.decode_wxgf(data, None, run))

    def test_downloader_decodes_wxgf_or_falls_back_to_network(self):
        cache = SimpleNamespace(image_bytes=lambda url: b"wxgf....\x00\x00\x00\x01xx")
        net = []
        good = powanjuan.cache_first_downloader(cache, lambda u, r, t: net.append(u) or FAKE_JPEG, decoder=lambda d: self.PNG)
        self.assertEqual(good(IMG1, "", 5), self.PNG)
        bad = powanjuan.cache_first_downloader(cache, lambda u, r, t: net.append(u) or FAKE_JPEG, decoder=lambda d: None)
        self.assertEqual(bad(IMG1, "", 5), FAKE_JPEG)
        self.assertEqual(net, [IMG1])


class FakeFA:
    def __init__(self):
        self.network_calls = []

    def fetch_html(self, url, timeout=30):
        return WALL_HTML

    def parse_article_html(self, html, base_url=""):
        return fetch_article.parse_article_html(html, base_url)

    def download_image(self, url, referer, timeout):
        self.network_calls.append(url)
        raise OSError("测试里不联网")

    def download_images(self, *args, **kwargs):
        return fetch_article.download_images(*args, **{**kwargs, "downloader": kwargs.get("downloader") or self.download_image})


class VerifyWallCacheRouteTests(unittest.TestCase):
    def setUp(self):
        powanjuan._WECHAT_CACHE.clear()
        self.addCleanup(powanjuan._WECHAT_CACHE.clear)

    def run_item(self, temp: Path, cache, config=None):
        powanjuan._WECHAT_CACHE["cache"] = cache
        fa = FakeFA()
        out = powanjuan.extract_one_item(
            temp, date(2026, 12, 9), {"id": "20261209-003", "type": "link", "url": SHARE_URL},
            {"wechat_cache": True, **(config or {})}, 30, fa, None)
        return out, fa

    def test_wall_backfilled_from_local_cache(self):
        with tempfile.TemporaryDirectory() as temp:
            out, fa = self.run_item(Path(temp), make_cache(Path(temp), with_second_image=True))
        self.assertTrue(out.get("wechat_cache"))
        self.assertIn("wechat_cache.py", out["tool"])
        self.assertEqual(out["status"], "待看图")  # 纯图帖：图优先，逐张看
        self.assertEqual(len(out["images"]), 2)
        self.assertEqual(fa.network_calls, [])
        self.assertIn("本机微信缓存补读", out["evidence"][0])

    def test_uncached_images_reported_not_faked(self):
        with tempfile.TemporaryDirectory() as temp:
            out, fa = self.run_item(Path(temp), make_cache(Path(temp)))
        self.assertEqual(len(out["images"]), 1)
        self.assertEqual(out["images_failed"], 1)
        self.assertEqual(fa.network_calls, [IMG2])
        self.assertIn("1 张图本机缓存里没有", out["limits"])

    def test_not_in_cache_stays_manual_without_habit_advice(self):
        with tempfile.TemporaryDirectory() as temp:
            empty = build_cache(Path(temp) / "empty", [])
            cache = wechat_cache.WeChatCache([empty], reader=lambda p: Path(p).read_bytes())
            out, _ = self.run_item(Path(temp), cache)
        self.assertEqual(out["status"], "需人工（验证墙）")
        self.assertNotIn("发给自己", out["limits"])

    def test_cache_disabled_by_config(self):
        with tempfile.TemporaryDirectory() as temp:
            out, _ = self.run_item(Path(temp), make_cache(Path(temp)), {"wechat_cache": False})
        self.assertEqual(out["status"], "需人工（验证墙）")


class WallRecheckTests(unittest.TestCase):
    def test_walled_extract_rechecked_on_rerun_only_when_cache_enabled(self):
        import json
        with tempfile.TemporaryDirectory() as temp:
            wall = Path(temp) / "a.json"
            wall.write_text(json.dumps({"status": "需人工（验证墙）"}), encoding="utf-8")
            done = Path(temp) / "b.json"
            done.write_text(json.dumps({"status": "全文已读"}), encoding="utf-8")
            self.assertTrue(powanjuan.wall_recheck(wall, {"wechat_cache": True}))
            self.assertFalse(powanjuan.wall_recheck(wall, {"wechat_cache": False}))
            self.assertFalse(powanjuan.wall_recheck(done, {"wechat_cache": True}))


HABIT_PHRASES = ("复制链接", "重新转给自己", "截图发给自己", "作为图片发给自己", "长按保存", "录屏/截图",
                 "把文字发给自己", "截图转给自己", "逐条转发给自己", "重新发给自己", "截图或逐条转发")


class NoForwardingHabitAdviceTests(unittest.TestCase):
    """他直接从微信「分享给自己」是对的：任何给他看的文字都不许让他改转发习惯。"""

    FILES = ["po-wan-juan/SKILL.md", "po-wan-juan/README.md", "README.md", "CHANGELOG.md",
             "po-wan-juan/references/carrier-workflows.md", "po-wan-juan/references/daily-loop.md",
             "po-wan-juan/references/daily-run-prompt.md", "po-wan-juan/references/data-and-templates.md",
             "po-wan-juan/references/coach-writing-standard.md", "po-wan-juan/scripts/powanjuan.py",
             "po-wan-juan/scripts/show-result.ps1", "po-wan-juan/scripts/windows-reminder.ps1",
             "examples/日摘-虚构示例.md"]

    def test_no_habit_phrases_anywhere(self):
        for rel in self.FILES:
            path = ROOT / rel
            if not path.is_file():
                continue
            text = path.read_text(encoding="utf-8-sig")
            for phrase in HABIT_PHRASES:
                self.assertFalse(phrase in text, f"{rel} 仍含「{phrase}」")

    def test_card_hints_and_materials_neutral(self):
        for status, reason, hint in powanjuan.CARD_STATUS.values():
            for phrase in HABIT_PHRASES + ("发给自己",):
                self.assertNotIn(phrase, hint)
        section = powanjuan.materials_section(date(2026, 12, 9), [
            {"id": "20261209-001", "status": "需人工（验证墙）", "needs_manual": SHARE_URL}])
        self.assertIn("本机微信缓存", section)
        self.assertNotIn("发给自己", section)


class VideoToolsTests(unittest.TestCase):
    def test_find_ffmpeg_in_winget_user_location(self):
        with tempfile.TemporaryDirectory() as temp:
            binary = Path(temp) / "Microsoft" / "WinGet" / "Packages" / "Gyan.FFmpeg_x" / "ffmpeg-9.1" / "bin" / "ffmpeg.exe"
            binary.parent.mkdir(parents=True)
            binary.write_bytes(b"")
            original = video_tools.shutil.which
            video_tools.shutil.which = lambda name: None
            try:
                self.assertEqual(video_tools.find_ffmpeg({}, environ={"LOCALAPPDATA": temp}), str(binary))
                self.assertIsNone(video_tools.find_ffmpeg({}, name="ffprobe", environ={"LOCALAPPDATA": temp}))
            finally:
                video_tools.shutil.which = original

    def test_configured_path_wins(self):
        with tempfile.TemporaryDirectory() as temp:
            exe = Path(temp) / "my-ffmpeg.exe"
            exe.write_bytes(b"")
            self.assertEqual(video_tools.find_ffmpeg({"video": {"ffmpeg": str(exe)}}), str(exe))

    def test_ytdlp_falls_back_to_python_module(self):
        original_which, original_find = video_tools.shutil.which, video_tools.importlib.util.find_spec
        video_tools.shutil.which = lambda name: None
        video_tools.importlib.util.find_spec = lambda name: object() if name == "yt_dlp" else None
        try:
            self.assertEqual(video_tools.ytdlp_command({}), [sys.executable, "-m", "yt_dlp"])
        finally:
            video_tools.shutil.which, video_tools.importlib.util.find_spec = original_which, original_find

    def test_download_media_never_uses_cookies(self):
        calls = []
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "media" / "audio.m4a"

            def run(args, **kwargs):
                calls.append(args)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(b"x")
                return SimpleNamespace(returncode=0, stdout=str(target).encode(), stderr=b"")
            original = video_tools.ytdlp_command
            video_tools.ytdlp_command = lambda config=None: ["yt-dlp"]
            try:
                got = video_tools.download_media("https://www.bilibili.com/video/BV1fictional0", Path(temp) / "media", run=run)
            finally:
                video_tools.ytdlp_command = original
        self.assertTrue(got["ok"])
        joined = " ".join(calls[0])
        self.assertIn("--no-cookies-from-browser", joined)
        self.assertNotIn("--cookies ", joined + " ")
        self.assertNotIn("--user-agent", joined)

    def test_transcribe_wav_in_chunks_with_fake_recognizer(self):
        class Stream:
            def __init__(self):
                self.result = SimpleNamespace(text="")

            def accept_waveform(self, rate, samples):
                self.result.text = f"虚构转写{len(samples) // rate}秒"

        class Recognizer:
            def create_stream(self):
                return Stream()

            def decode_stream(self, stream):
                pass
        with tempfile.TemporaryDirectory() as temp:
            wav_path = Path(temp) / "a.wav"
            with wave.open(str(wav_path), "wb") as handle:
                handle.setnchannels(1)
                handle.setsampwidth(2)
                handle.setframerate(16000)
                handle.writeframes(b"\0\0" * 16000 * 30)
            segments = video_tools.transcribe_wav(wav_path, Path(temp), lambda d: Recognizer())
        self.assertEqual([s["text"] for s in segments], ["虚构转写25秒", "虚构转写5秒"])
        self.assertEqual(segments[1]["start"], 25.0)


class FakeVT:
    def __init__(self, asr_ok=True, frames=2, download_ok=True):
        self.asr_ok, self.frames, self.download_ok = asr_ok, frames, download_ok
        self.asr_urls = []

    def find_ffmpeg(self, config=None, name="ffmpeg", environ=None):
        return "ffmpeg" if self.frames else None

    def ytdlp_command(self, config=None):
        return ["yt-dlp"]

    def asr_available(self, config=None):
        return True

    def extract_frames(self, path, out_dir, count=8, config=None):
        out_dir.mkdir(parents=True, exist_ok=True)
        files = []
        for i in range(self.frames):
            f = out_dir / f"frame{i + 1:02d}.jpg"
            f.write_bytes(FAKE_JPEG)
            files.append(f)
        return files

    def _write(self, out_dir):
        out_dir.mkdir(parents=True, exist_ok=True)
        f = out_dir / "asr-transcript.txt"
        f.write_text("[00:00:00] 虚构的逐字稿内容", encoding="utf-8")
        return {"ok": True, "text_file": str(f), "chars": 8, "model": "fake-sensevoice"}

    def asr_media(self, media, out_dir, config=None):
        return self._write(out_dir) if self.asr_ok else {"ok": False, "error": "转写结果为空"}

    def asr_url(self, url, out_dir, config=None, timeout=900):
        self.asr_urls.append(url)
        return self._write(out_dir) if self.asr_ok else {"ok": False, "error": "下载失败"}

    def download_media(self, url, out_dir, audio_only=True, config=None, timeout=900):
        if not self.download_ok:
            return {"ok": False, "file": None, "error": "yt-dlp 下载失败：虚构"}
        out_dir.mkdir(parents=True, exist_ok=True)
        f = out_dir / "video.mp4"
        f.write_bytes(b"fake")
        return {"ok": True, "file": str(f), "error": None}


class PipelineVideoTests(unittest.TestCase):
    def setUp(self):
        self.saved = dict(powanjuan._VIDEO_TOOLS)
        self.addCleanup(lambda: (powanjuan._VIDEO_TOOLS.clear(), powanjuan._VIDEO_TOOLS.update(self.saved)))
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def use(self, vt):
        powanjuan._VIDEO_TOOLS["mod"] = vt
        return vt

    def test_video_file_frames_plus_transcript(self):
        self.use(FakeVT())
        base = self.root / "inbox" / "2026-12-09" / "解压" / "附件"
        base.mkdir(parents=True)
        (base / "v.mp4").write_bytes(b"fake")
        out = powanjuan.extract_one_item(self.root, date(2026, 12, 9),
                                         {"id": "20261209-001", "type": "image", "carrier": "视频文件", "path": "附件/v.mp4"},
                                         {"_video_parse": True}, 30, None, None)
        self.assertEqual(out["status"], "全文已读（本地转写）")
        self.assertIn("虚构的逐字稿", out["text"])
        self.assertEqual(len(out["images"]), 2)
        self.assertTrue(powanjuan.is_unread(out))  # 帧没看完仍算未读

    def test_other_video_link_classified_and_processed(self):
        self.assertEqual(powanjuan.classify_url("https://www.youtube.com/watch?v=fictional"), "其他视频")
        self.assertEqual(powanjuan.classify_url("https://v.douyin.com/fictional/"), "其他视频")
        self.use(FakeVT())
        out = powanjuan.extract_one_item(self.root, date(2026, 12, 9),
                                         {"id": "20261209-002", "type": "link", "url": "https://www.youtube.com/watch?v=fictional"},
                                         {"_video_parse": True}, 30, None, None)
        self.assertEqual(out["status"], "全文已读（本地转写）")
        self.assertFalse(list(self.root.rglob("video.mp4")))  # 下载的视频转写后删除

    def test_other_video_download_failure_is_honest(self):
        self.use(FakeVT(download_ok=False))
        out = powanjuan.extract_one_item(self.root, date(2026, 12, 9),
                                         {"id": "20261209-002", "type": "link", "url": "https://www.youtube.com/watch?v=fictional"},
                                         {"_video_parse": True}, 30, None, None)
        self.assertTrue(powanjuan.is_unread(out))
        self.assertIn("下载失败", out["status"])

    def test_bili_without_subtitles_uses_local_asr(self):
        vt = self.use(FakeVT())
        orig_cookies, orig_api = bili_cc.cookies_from_cdp, bili_cc.api_get
        bili_cc.cookies_from_cdp = lambda *a, **k: ({}, "无登录", [])

        def api(url, jar, timeout=20.0, send_cookies=True):
            if "web-interface/view" in url:
                return {"code": 0, "data": {"cid": 1, "title": "虚构视频", "duration": 60}}
            return {"code": 0, "data": {"subtitle": {"subtitles": []}}}
        bili_cc.api_get = api
        try:
            out = powanjuan.extract_one_item(
                self.root, date(2026, 12, 9),
                {"id": "20261209-004", "type": "link", "url": "https://www.bilibili.com/video/BV1fictiona1/"},
                {"_video_parse": True}, 30, None, bili_cc)
        finally:
            bili_cc.cookies_from_cdp, bili_cc.api_get = orig_cookies, orig_api
        self.assertEqual(out["subtitle_level"], "asr")
        self.assertTrue(out["status"].startswith("全文已读（本地转写）"))
        self.assertIn("虚构的逐字稿", out["text"])
        self.assertEqual(len(vt.asr_urls), 1)

    def test_bili_cc_still_preferred_over_asr(self):
        vt = self.use(FakeVT())
        orig_cookies, orig_api = bili_cc.cookies_from_cdp, bili_cc.api_get
        bili_cc.cookies_from_cdp = lambda *a, **k: ({}, "无登录", [])

        def api(url, jar, timeout=20.0, send_cookies=True):
            if "web-interface/view" in url:
                return {"code": 0, "data": {"cid": 1, "title": "虚构视频", "duration": 60}}
            if "player/v2" in url:
                return {"code": 0, "data": {"subtitle": {"subtitles": [{"lan": "zh-CN", "subtitle_url": "//example.com/cc.json"}]}}}
            return {"body": [{"from": 0, "to": 1, "content": "虚构CC字幕"}]}
        bili_cc.api_get = api
        try:
            out = powanjuan.extract_one_item(
                self.root, date(2026, 12, 9),
                {"id": "20261209-005", "type": "link", "url": "https://www.bilibili.com/video/BV1fictiona1/"},
                {"_video_parse": True}, 30, None, bili_cc)
        finally:
            bili_cc.cookies_from_cdp, bili_cc.api_get = orig_cookies, orig_api
        self.assertEqual(out["subtitle_level"], "cc")
        self.assertEqual(vt.asr_urls, [])


if __name__ == "__main__":
    unittest.main()
