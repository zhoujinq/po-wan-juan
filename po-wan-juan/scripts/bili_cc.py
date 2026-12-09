#!/usr/bin/env python3
r"""B站 CC 字幕取数（v1.0.0，纯标准库）。

路线（按 2026-12-02 本机实测结论固定，第2轮起方案B为默认）：
- 不走 yt-dlp cookie 解密：Edge 独占锁 + Edge/Chrome v20 应用绑定加密，离线解不开。
- 方案B（默认）：CDP 连接使用者主 Edge 的调试端口（默认 127.0.0.1:9222，可配置）。
  Edge 需经 edge-debug-helper.ps1 确认重启后带 --remote-debugging-port 启动
  （Edge 158 有头模式默认档会静默忽略调试开关，helper 用 junction 路径表象绕过，
  见 evidence\bili-cc\Edge158-调试端口实测.md）。Network.getCookies 取 SESSDATA 等
  登录 cookie，**只在进程内存使用**，随后调 B站字幕 API。
- 方案A（可选兜底）：仅当专用 Edge 档目录已存在时，以 --headless=new 拉起该档
  检查登录态；已登录才启用，未登录不新建档、不启用。
- 全都不可用：该条标「需B站登录/需开启Edge调试端口」，降级链继续
  （AI字幕→本地ASR→无字幕），日志与失败/待办清单可见，绝不静默。

安全不变量：cookie 值绝不写入任何文件、日志、仓库或对话；本模块输出的 JSON
只含登录与否、来源、字幕统计等非敏感字段；任何异常文本先按已知 cookie 值脱敏。
浏览器自身的加密 cookie 存储是浏览器登录的固有行为，本工具不读取、不导出。

字幕 API 配方：view→cid；player/v2→subtitles[]；lan 非 ai- 前缀为 UP主 CC，
ai- 前缀为登录态 AI 字幕。降级链：CC → AI 字幕 → 用户导出字幕（VCaption .md/.srt，
零登录兜底，--user-export）→ 本地 ASR（若可用）→ 标「无字幕」，
每一级尝试都写进结果的 attempts，绝不静默失败。用户显式贴导出时默认最先使用。
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

VERSION = "1.0.1"

DEFAULT_CDP_PORT = 9222
HELPER_HINT_PORT = "需开启Edge调试端口：运行 po-wan-juan\\scripts\\edge-debug-helper.ps1（会先征得确认再重启Edge）"
HELPER_HINT_LOGIN = "需B站登录：请在带调试端口的主 Edge 里登录 B站后重跑"
NEEDS_ACTION_MARK = "需B站登录/需开启Edge调试端口"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
BILI_URLS = [
    "https://www.bilibili.com",
    "https://api.bilibili.com",
    "https://passport.bilibili.com",
]
LOGIN_COOKIE_NAMES = ("SESSDATA", "bili_jct", "DedeUserID")
BV_RE = re.compile(r"(BV[0-9A-Za-z]{10})")
AV_RE = re.compile(r"(?:^|[/=?&])av(\d+)", re.IGNORECASE)

EDGE_CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]
CHROME_CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
]


class BiliCCError(Exception):
    """带脱敏能力的错误：构造时传入 secrets，输出前自动替换为 [REDACTED]。"""

    def __init__(self, message: str, secrets: tuple[str, ...] = ()):
        self.secrets = tuple(s for s in secrets if s)
        super().__init__(redact(message, self.secrets))


def redact(text: str, secrets: tuple[str, ...]) -> str:
    for value in secrets:
        if value:
            text = text.replace(value, "[REDACTED]")
    return text


# ---- 最小 RFC6455 WebSocket 客户端（ws://，文本帧；CDP 只需这些） ----

class MiniWebSocket:
    def __init__(self, sock: socket.socket):
        self.sock = sock
        self._buf = b""

    @classmethod
    def connect(cls, host: str, port: int, path: str, timeout: float = 20.0) -> "MiniWebSocket":
        sock = socket.create_connection((host, port), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        request = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        sock.sendall(request.encode())
        response = b""
        while b"\r\n\r\n" not in response:
            chunk = sock.recv(4096)
            if not chunk:
                sock.close()
                raise BiliCCError("CDP WebSocket 握手失败：连接被关闭")
            response += chunk
        head, _, rest = response.partition(b"\r\n\r\n")
        if b"101" not in head.split(b"\r\n")[0]:
            sock.close()
            raise BiliCCError("CDP WebSocket 握手失败：未返回 101")
        expected = base64.b64encode(
            hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()
        ).decode()
        if expected.encode() not in head:
            sock.close()
            raise BiliCCError("CDP WebSocket 握手失败：Accept 校验不通过")
        ws = cls(sock)
        ws._buf = rest
        return ws

    def _read_exact(self, count: int) -> bytes:
        while len(self._buf) < count:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise BiliCCError("CDP WebSocket 连接中断")
            self._buf += chunk
        data, self._buf = self._buf[:count], self._buf[count:]
        return data

    def send_text(self, text: str) -> None:
        payload = text.encode("utf-8")
        header = bytearray([0x81])
        length = len(payload)
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack(">H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack(">Q", length))
        mask = os.urandom(4)
        header.extend(mask)
        masked = bytes(byte ^ mask[i % 4] for i, byte in enumerate(payload))
        self.sock.sendall(bytes(header) + masked)

    def recv_text(self) -> str:
        parts: list[bytes] = []
        while True:
            first, second = self._read_exact(2)
            fin = first & 0x80
            opcode = first & 0x0F
            masked = second & 0x80
            length = second & 0x7F
            if length == 126:
                length = struct.unpack(">H", self._read_exact(2))[0]
            elif length == 127:
                length = struct.unpack(">Q", self._read_exact(8))[0]
            mask = self._read_exact(4) if masked else b""
            payload = self._read_exact(length) if length else b""
            if masked:
                payload = bytes(byte ^ mask[i % 4] for i, byte in enumerate(payload))
            if opcode == 0x8:  # close
                raise BiliCCError("CDP WebSocket 被对端关闭")
            if opcode == 0x9:  # ping → pong
                self._send_pong(payload)
                continue
            if opcode == 0xA:
                continue
            parts.append(payload)
            if fin:
                return b"".join(parts).decode("utf-8", errors="replace")

    def _send_pong(self, payload: bytes) -> None:
        mask = os.urandom(4)
        masked = bytes(byte ^ mask[i % 4] for i, byte in enumerate(payload))
        self.sock.sendall(bytes([0x8A, 0x80 | len(payload)]) + mask + masked)

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass


# ---- CDP：取 cookie（只在内存） ----

def http_json(url: str, timeout: float = 10.0) -> dict:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8", errors="replace"))


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def find_browser(candidates: list[str]) -> str | None:
    for path in candidates:
        if Path(path).is_file():
            return path
    return None


def launch_edge(profile_dir: Path, port: int, headless: bool, extra_args: list[str] | None = None) -> subprocess.Popen:
    edge = find_browser(EDGE_CANDIDATES)
    if not edge:
        raise BiliCCError("找不到 Edge 可执行文件（标准安装路径）")
    profile_dir.mkdir(parents=True, exist_ok=True)
    args = [
        edge,
        f"--remote-debugging-port={port}",
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-gpu",
        "--disable-extensions",
        "--disable-background-networking",
        "--disable-sync",
    ]
    if headless:
        args.append("--headless=new")
    args.extend(extra_args or [])
    return subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def wait_debugger(port: int, timeout: float = 25.0) -> str:
    deadline = time.monotonic() + timeout
    last_error = ""
    while time.monotonic() < deadline:
        try:
            info = http_json(f"http://127.0.0.1:{port}/json/version", timeout=3)
            ws_url = info.get("webSocketDebuggerUrl", "")
            if ws_url:
                return ws_url
        except Exception as exc:  # 端口尚未就绪
            last_error = str(exc)
        time.sleep(0.4)
    raise BiliCCError(f"CDP 调试端口 {port} 未在 {timeout:.0f}s 内就绪：{last_error}")


def page_ws_url(port: int, timeout: float = 10.0) -> str:
    """Network 域挂在 page 会话上：取一个 page 目标的 WS 端点，没有就新建。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            targets = http_json(f"http://127.0.0.1:{port}/json/list", timeout=3)
            for target in targets:
                if target.get("type") == "page" and target.get("webSocketDebuggerUrl"):
                    return target["webSocketDebuggerUrl"]
            request = urllib.request.Request(
                f"http://127.0.0.1:{port}/json/new?about:blank", method="PUT",
                headers={"User-Agent": USER_AGENT},
            )
            with urllib.request.urlopen(request, timeout=5) as response:
                target = json.loads(response.read().decode("utf-8", errors="replace"))
            if target.get("webSocketDebuggerUrl"):
                return target["webSocketDebuggerUrl"]
        except Exception:
            pass
        time.sleep(0.4)
    raise BiliCCError(f"CDP 端口 {port} 上没有可用的 page 目标")


def cdp_get_cookies(ws_url: str, urls: list[str], timeout: float = 20.0) -> list[dict]:
    """经 CDP 取 cookie。返回值只在调用方内存中使用，绝不落盘。"""
    match = re.match(r"ws://([^:/]+):(\d+)(/.*)", ws_url)
    if not match:
        raise BiliCCError(f"无法解析 CDP WebSocket 地址：{ws_url}")
    host, port, path = match.group(1), int(match.group(2)), match.group(3)
    ws = MiniWebSocket.connect(host, port, path, timeout=timeout)
    try:
        ws.send_text(json.dumps({"id": 1, "method": "Network.getCookies", "params": {"urls": urls}}))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            message = json.loads(ws.recv_text())
            if message.get("id") == 1:
                if "error" in message:
                    raise BiliCCError(f"Network.getCookies 失败：{message['error'].get('message', '')}")
                return message.get("result", {}).get("cookies", [])
        raise BiliCCError("Network.getCookies 超时")
    finally:
        ws.close()


def cookies_from_cdp(profile_dir: Path | None, connect_port: int | None = DEFAULT_CDP_PORT,
                     port: int | None = None, headless_timeout: float = 25.0,
                     attempts: list | None = None) -> tuple[dict[str, str], str, list[str]]:
    """返回 (cookie 字典[仅内存], 来源说明, 登录 cookie 名单)。

    方案B（默认）：先连主 Edge 调试端口（connect_port，默认 9222；0=显式禁用）。
    连不上→记录可见提示；方案A兜底仅当专用档目录已存在（headless 拉起检查登录态，
    已登录才启用，绝不新建档）。全都不可用返回空字典，由上层标
    「需B站登录/需开启Edge调试端口」并继续降级链，绝不静默。
    attempts 传入调用方的列表时，逐路径追加诊断（不含 cookie 值）。
    """
    notes = attempts if attempts is not None else []
    use_port = DEFAULT_CDP_PORT if connect_port is None else connect_port
    proc = None
    try:
        if use_port:
            try:
                wait_debugger(use_port, timeout=4)
                ws_url = page_ws_url(use_port)
                cookies = cdp_get_cookies(ws_url, BILI_URLS)
                jar = {c["name"]: c["value"] for c in cookies if c.get("name")}
                present = [name for name in LOGIN_COOKIE_NAMES if jar.get(name)]
                notes.append({"level": "cdp-port", "result": "ok", "port": use_port,
                              "login": "SESSDATA" in present})
                if "SESSDATA" not in present:
                    notes.append({"level": "cdp-port", "result": "not-logged-in",
                                  "reason": "调试端口已开，但主 Edge 未登录 B站",
                                  "hint": HELPER_HINT_LOGIN})
                return jar, f"主Edge调试端口(127.0.0.1:{use_port})", present
            except BiliCCError as exc:
                notes.append({"level": "cdp-port", "result": "unavailable", "port": use_port,
                              "reason": str(exc), "hint": HELPER_HINT_PORT})
        else:
            notes.append({"level": "cdp-port", "result": "skipped",
                          "reason": "connect_port=0，显式禁用主端口路径"})
        # 方案A兜底：仅当专用档已配置且目录已存在（不新建档）
        if profile_dir is not None and Path(profile_dir).is_dir():
            use_free = port or free_port()
            proc = launch_edge(Path(profile_dir), use_free, headless=True, extra_args=["about:blank"])
            try:
                wait_debugger(use_free, timeout=headless_timeout)
                ws_url = page_ws_url(use_free)
                cookies = cdp_get_cookies(ws_url, BILI_URLS)
            except BiliCCError as exc:
                notes.append({"level": "profile-fallback", "result": "failed", "reason": str(exc)})
                return {}, "无登录（主端口不可用，专用档兜底失败）", []
            jar = {c["name"]: c["value"] for c in cookies if c.get("name")}
            present = [name for name in LOGIN_COOKIE_NAMES if jar.get(name)]
            if "SESSDATA" in present:
                notes.append({"level": "profile-fallback", "result": "ok", "login": True})
                return jar, "专用Edge档兜底(headless+CDP)", present
            notes.append({"level": "profile-fallback", "result": "not-logged-in",
                          "reason": "专用档未登录 B站，方案A兜底不启用",
                          "hint": "如用方案A：bili_cc.py login --profile-dir <专用档> 完成一次性登录"})
            return {}, "无登录（主Edge端口未开，专用档未登录）", []
        notes.append({"level": "profile-fallback", "result": "skipped",
                      "reason": "未配置已存在的专用档，方案A兜底不启用"})
        return {}, "无登录（主Edge端口未开且无已登录专用档）", []
    finally:
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()


def cookie_header(jar: dict[str, str]) -> str:
    return "; ".join(f"{name}={value}" for name, value in jar.items())


# ---- 用户导出字幕（VCaption .md / .srt，零登录兜底，第3轮 A5） ----

VC_LINE_RE = re.compile(r"^(?:(\d{1,2}):)?(\d{1,2}):(\d{2})\s+(.+)$")
SRT_TIME_RE = re.compile(
    r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})"
)


def parse_vcaption_export(text: str) -> dict:
    """VCaption 导出 .md：首行 # 标题、> 链接/署名、## 章节，随后每行 MM:SS 文本。

    同时容错 HH:MM:SS（长视频超过 1 小时后 VCaption 用三段式）。
    找不到任何时间戳行 → 明确报错，不静默。
    """
    title = None
    link = None
    segments: list[dict] = []
    skipped = 0
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            if title is None and stripped.startswith("# "):
                title = stripped[2:].strip()
            continue
        if stripped.startswith(">"):
            if link is None:
                match = re.search(r"https?://\S+", stripped)
                if match:
                    link = match.group(0)
            continue
        match = VC_LINE_RE.match(stripped)
        if match:
            hours, minutes, seconds, content = match.groups()
            start = (int(hours) * 3600 if hours else 0) + int(minutes) * 60 + int(seconds)
            segments.append({"from": start, "content": content.strip()})
        else:
            skipped += 1
    if not segments:
        raise BiliCCError(
            "字幕导出格式不识别：未找到任何「MM:SS 文本」或「HH:MM:SS 文本」时间戳行（VCaption .md）"
        )
    return {"format": "vcaption-md", "title": title, "link": link,
            "segments": segments, "skipped_lines": skipped}


def parse_srt(text: str) -> dict:
    """标准 SRT：序号行可缺，时间轴 HH:MM:SS,mmm --> HH:MM:SS,mmm，随后文本行。"""
    segments: list[dict] = []
    skipped = 0
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        if not lines:
            continue
        time_index = next((i for i, line in enumerate(lines) if SRT_TIME_RE.search(line)), None)
        if time_index is None:
            skipped += 1
            continue
        match = SRT_TIME_RE.search(lines[time_index])
        values = [int(group) for group in match.groups()]
        start = values[0] * 3600 + values[1] * 60 + values[2] + values[3] / 1000
        end = values[4] * 3600 + values[5] * 60 + values[6] + values[7] / 1000
        content = "\n".join(lines[time_index + 1:])
        if not content:
            skipped += 1
            continue
        segments.append({"from": round(start, 3), "to": round(end, 3), "content": content})
    if not segments:
        raise BiliCCError(
            "字幕导出格式不识别：未找到任何 SRT 时间轴行（HH:MM:SS,mmm --> HH:MM:SS,mmm）"
        )
    return {"format": "srt", "title": None, "link": None,
            "segments": segments, "skipped_lines": skipped}


def load_user_export(path: Path) -> dict:
    """按扩展名分派解析用户贴的导出文件；不存在/不识别给明确报错。"""
    path = Path(path).expanduser()
    if not path.is_file():
        raise BiliCCError(f"用户导出字幕文件不存在：{path}")
    raw = path.read_text(encoding="utf-8-sig", errors="replace")
    suffix = path.suffix.lower()
    if suffix in {".md", ".markdown"}:
        data = parse_vcaption_export(raw)
    elif suffix == ".srt":
        data = parse_srt(raw)
    elif suffix == ".txt":
        try:
            data = parse_vcaption_export(raw)
        except BiliCCError:
            data = parse_srt(raw)
    else:
        raise BiliCCError(f"不支持的导出扩展名 {suffix or '无'}：仅支持 .md/.srt（VCaption 导出）")
    data["path"] = str(path)
    return data


def _finish_with_export(result: dict, export_data: dict, out_dir: Path,
                        bvid: str | None, attempts: list, duration=None) -> None:
    """用用户导出字幕完成结果：写盘格式与 CC/AI 一致，来源标「用户导出(VCaption/SRT)」。"""
    segments = export_data["segments"]
    for index, segment in enumerate(segments):
        if "to" not in segment:
            if index + 1 < len(segments):
                segment["to"] = segments[index + 1]["from"]
            else:
                segment["to"] = duration if duration and duration > segment["from"] else segment["from"] + 2
    text = "\n".join(segment["content"] for segment in segments)
    stem = bvid or result.get("bvid") or "video"
    subtitle_file = out_dir / f"{stem}-subtitle.json"
    text_file = out_dir / f"{stem}-subtitle.txt"
    subtitle_file.write_text(json.dumps(segments, ensure_ascii=False, indent=1), encoding="utf-8")
    text_file.write_text(text, encoding="utf-8")
    source_label = "用户导出(VCaption)" if export_data["format"] == "vcaption-md" else "用户导出(SRT)"
    link = export_data.get("link") or ""
    if bvid and link:
        match = BV_RE.search(link)
        if match and match.group(1) != bvid:
            attempts.append({"level": "user-export", "result": "note",
                             "reason": f"导出文件链接 BV={match.group(1)} 与请求 BV={bvid} 不一致，按用户显式指定继续"})
    attempts.append({"level": "user-export", "result": "ok", "source": source_label,
                     "segments": len(segments), "file": export_data.get("path", "")})
    result.update(
        ok=True, level="user-export", lan=None,
        title=result.get("title") or export_data.get("title"),
        chars=len(re.sub(r"\s+", "", text)), segments_count=len(segments),
        subtitle_file=str(subtitle_file), text_file=str(text_file),
        subtitle_source=source_label, needs_action=None,
    )


# ---- B站字幕 API ----

def extract_bvid(url_or_bvid: str) -> str:
    match = BV_RE.search(url_or_bvid)
    if not match:
        raise BiliCCError(f"链接中找不到 BV 号：{url_or_bvid}")
    return match.group(1)


def extract_video_id(url_or_id: str) -> tuple[str, str]:
    """支持 BV 号与老 av 号；返回 (参数名, 值)。"""
    match = BV_RE.search(url_or_id)
    if match:
        return "bvid", match.group(1)
    match = AV_RE.search(url_or_id)
    if match:
        return "aid", match.group(1)
    raise BiliCCError(f"链接中找不到 BV/av 号：{url_or_id}")


def api_get(url: str, jar: dict[str, str], timeout: float = 20.0, send_cookies: bool = True) -> dict:
    headers = {"User-Agent": USER_AGENT, "Referer": "https://www.bilibili.com"}
    if jar and send_cookies:
        headers["Cookie"] = cookie_header(jar)
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8", errors="replace"))
    except Exception as exc:
        raise BiliCCError(str(exc), secrets=tuple(jar.values())) from exc


def fetch_subtitle(url_or_id: str, out_dir: Path, profile_dir: Path | None = None,
                   connect_port: int | None = DEFAULT_CDP_PORT, prefer: str = "cc",
                   timeout: float = 60.0, asr_cmd: str | None = None,
                   no_login: bool = False, user_export: str | Path | None = None,
                   user_export_priority: bool = True, asr_func=None) -> dict:
    """取一个 B站视频的字幕，按降级链尝试，返回可落盘的结果摘要（不含 cookie 值）。

    prefer="cc"：UP主 CC 优先；prefer="ai"：跳过 CC 直接 AI（用于降级实测）。
    no_login=True：完全不取 cookie，验证公开可得性。
    user_export：用户贴的 VCaption 导出 .md/.srt 路径（零登录兜底）。
      user_export_priority=True（默认，用户显式贴时）：最先使用，不取 cookie；
      False：排在 CC/AI（需登录）之后、本地 ASR 之前。格式不识别给明确报错。
    asr_func：v1.5.1 本机转写兜底，asr_func(url, out_dir) -> {ok, text_file, chars, error}
      （破万卷传 video_tools.asr_url：yt-dlp 下音频 → SenseVoice-Small）。
    """
    started = time.monotonic()
    out_dir.mkdir(parents=True, exist_ok=True)
    id_kind, id_value = extract_video_id(url_or_id)
    bvid = id_value if id_kind == "bvid" else None
    attempts: list[dict] = []
    export_data = None
    export_error = None
    if user_export:
        try:
            export_data = load_user_export(Path(user_export))
        except BiliCCError as exc:
            export_error = str(exc)
    export_first = bool(user_export and user_export_priority)
    jar: dict[str, str] = {}
    source = "无登录"
    present: list[str] = []
    if not no_login and not export_first:
        try:
            jar, source, present = cookies_from_cdp(profile_dir, connect_port, attempts=attempts)
        except BiliCCError as exc:
            attempts.append({"level": "cookie", "result": "failed", "reason": str(exc)})
            source = "取cookie失败，转无登录尝试"
    logged_in = "SESSDATA" in present
    needs_action = None if (no_login or logged_in or export_first) else NEEDS_ACTION_MARK
    if needs_action:
        attempts.append({"level": "degrade", "result": "marked",
                         "reason": f"{NEEDS_ACTION_MARK}；降级链继续（AI字幕→用户导出→本地ASR→无字幕）",
                         "hint": HELPER_HINT_PORT})
    login_path = ("main-port" if source.startswith("主Edge调试端口")
                  else "profile-fallback" if source.startswith("专用Edge档兜底") else "none")

    result: dict = {
        "ok": False, "tool": f"bili_cc.py v{VERSION}", "bvid": bvid,
        "url": url_or_id, "login": logged_in, "cookie_source": source,
        "login_cookies_present": present, "login_path": login_path,
        "needs_action": needs_action, "level": "none", "lan": None,
        "title": None, "cid": None, "video_duration_seconds": None,
        "chars": 0, "segments_count": 0, "subtitle_file": None, "text_file": None,
        "subtitle_source": None, "attempts": attempts, "error": None,
    }
    secrets = tuple(jar.values())

    # 用户显式贴导出：优先使用，零登录（不取 cookie）；格式不识别→明确报错
    if user_export and user_export_priority:
        if export_error:
            attempts.append({"level": "user-export", "result": "failed", "reason": export_error})
            result["error"] = export_error
            result["elapsed_seconds"] = round(time.monotonic() - started, 2)
            return result
        result["cookie_source"] = "无需登录（用户导出）"
        try:
            view = api_get(f"https://api.bilibili.com/x/web-interface/view?{id_kind}={id_value}",
                           {}, timeout, send_cookies=False)
            if view.get("code") == 0:
                data = view["data"]
                result.update(title=data.get("title"), cid=data.get("cid"),
                              video_duration_seconds=data.get("duration"),
                              bvid=data.get("bvid") or bvid)
        except BiliCCError as exc:
            attempts.append({"level": "view", "result": "unavailable",
                             "reason": f"匿名 view API 不可用（离线可用导出文件标题）：{exc}"})
        _finish_with_export(result, export_data, out_dir, result.get("bvid") or bvid,
                            attempts, duration=result.get("video_duration_seconds"))
        result["elapsed_seconds"] = round(time.monotonic() - started, 2)
        return result

    try:
        view = api_get(f"https://api.bilibili.com/x/web-interface/view?{id_kind}={id_value}", jar, timeout)
        if view.get("code") != 0:
            raise BiliCCError(f"view API code={view.get('code')} message={view.get('message', '')}", secrets)
        data = view["data"]
        cid = data["cid"]
        bvid = data.get("bvid") or bvid
        result.update(bvid=bvid, title=data.get("title"), cid=cid,
                      video_duration_seconds=data.get("duration"),
                      owner=(data.get("owner") or {}).get("name"))
        player = api_get(f"https://api.bilibili.com/x/player/v2?bvid={bvid}&cid={cid}", jar, timeout)
        if player.get("code") != 0:
            raise BiliCCError(f"player/v2 API code={player.get('code')} message={player.get('message', '')}", secrets)
        subtitle_block = ((player.get("data") or {}).get("subtitle") or {})
        subtitles = subtitle_block.get("subtitles") or []
        cc = [s for s in subtitles if not str(s.get("lan", "")).startswith("ai-")]
        ai = [s for s in subtitles if str(s.get("lan", "")).startswith("ai-")]
        attempts.append({"level": "list", "result": "ok",
                         "need_login_subtitle": subtitle_block.get("need_login_subtitle"),
                         "subtitles": [{"lan": s.get("lan"), "ai_type": s.get("ai_type", 0)} for s in subtitles]})

        chosen, level = None, None
        if prefer == "cc":
            if cc:
                chosen, level = cc[0], "cc"
                attempts.append({"level": "cc", "result": "ok", "lan": chosen.get("lan")})
            else:
                attempts.append({"level": "cc", "result": "absent", "reason": "字幕清单为空或无 UP主 CC"})
                if ai:
                    chosen, level = ai[0], "ai"
        elif ai:
            chosen, level = ai[0], "ai"
            attempts.append({"level": "cc", "result": "skipped", "reason": "prefer=ai（降级实测）"})
        if level == "ai":
            attempts.append({"level": "ai", "result": "ok", "lan": chosen.get("lan"),
                             "note": "登录态 AI 字幕" if logged_in else "无登录拿到的 AI 字幕"})

        if chosen is not None:
            subtitle_url = chosen.get("subtitle_url", "")
            if subtitle_url.startswith("//"):
                subtitle_url = "https:" + subtitle_url
            body = api_get(subtitle_url, jar, timeout, send_cookies=False)
            segments = body.get("body") or []
            if not segments:
                raise BiliCCError("字幕 JSON 的 body 为空", secrets)
            text = "\n".join(str(seg.get("content", "")) for seg in segments)
            subtitle_file = out_dir / f"{bvid}-subtitle.json"
            text_file = out_dir / f"{bvid}-subtitle.txt"
            subtitle_file.write_text(json.dumps(segments, ensure_ascii=False, indent=1), encoding="utf-8")
            text_file.write_text(text, encoding="utf-8")
            result.update(
                ok=True, level=level, lan=chosen.get("lan"),
                chars=len(re.sub(r"\s+", "", text)), segments_count=len(segments),
                subtitle_file=str(subtitle_file), text_file=str(text_file),
            )
        else:
            # 降级链：CC/AI（需登录）之后、本地 ASR 之前——用户导出字幕（零登录兜底）
            used_export = False
            if export_data is not None:
                _finish_with_export(result, export_data, out_dir, bvid, attempts,
                                    duration=data.get("duration"))
                used_export = True
            elif export_error:
                attempts.append({"level": "user-export", "result": "failed", "reason": export_error})
            asr_done = False
            if not used_export and asr_func is not None:
                try:
                    got = asr_func(url_or_id, out_dir)
                except Exception as exc:
                    got = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
                if got.get("ok") and got.get("text_file"):
                    asr_done = True
                    attempts.append({"level": "asr", "result": "ok", "model": got.get("model")})
                    result.update(ok=True, level="asr", text_file=got["text_file"], chars=got.get("chars", 0),
                                  subtitle_source="本机转写（yt-dlp 音频 + SenseVoice-Small）")
                else:
                    attempts.append({"level": "asr", "result": "failed",
                                     "reason": redact(str(got.get("error") or "未知"), secrets)})
            elif not used_export and asr_cmd:
                exe = shutil.which(asr_cmd.split()[0].strip('"'))
                if exe:
                    try:
                        completed = subprocess.run(
                            asr_cmd.format(url=url_or_id, out=str(out_dir), bvid=bvid),
                            shell=True, capture_output=True, text=True, timeout=timeout,
                        )
                        if completed.returncode == 0:
                            asr_done = True
                            attempts.append({"level": "asr", "result": "ok"})
                            result.update(ok=True, level="asr")
                        else:
                            attempts.append({"level": "asr", "result": "failed",
                                             "reason": redact(completed.stderr[-300:], secrets)})
                    except Exception as exc:
                        attempts.append({"level": "asr", "result": "failed", "reason": redact(str(exc), secrets)})
                else:
                    attempts.append({"level": "asr", "result": "unavailable", "reason": "ASR 命令不存在"})
            elif not used_export:
                attempts.append({"level": "asr", "result": "unavailable", "reason": "本机未配置本地 ASR"})
            else:
                attempts.append({"level": "asr", "result": "skipped", "reason": "用户导出字幕已满足，无需 ASR"})
            if not used_export and not asr_done:
                attempts.append({"level": "none", "result": "marked", "reason": "无字幕：CC/AI/用户导出/ASR 均不可得"})
                result.update(ok=True, level="none")
    except BiliCCError as exc:
        result["error"] = redact(str(exc), secrets)
        attempts.append({"level": "fatal", "result": "failed", "reason": result["error"]})
    except Exception as exc:
        result["error"] = redact(f"{type(exc).__name__}: {exc}", secrets)
        attempts.append({"level": "fatal", "result": "failed", "reason": result["error"]})
    result["elapsed_seconds"] = round(time.monotonic() - started, 2)
    # 出口保险：整个结果序列化后仍不得含任何 cookie 值
    serialized = json.dumps(result, ensure_ascii=False)
    for value in secrets:
        if value and value in serialized:
            raise BiliCCError("结果序列化意外包含 cookie 值，已中止输出", secrets)
    return result


# ---- 登录态检查与浏览器检测 ----

def check_login(profile_dir: Path | None, connect_port: int | None = DEFAULT_CDP_PORT) -> dict:
    started = time.monotonic()
    attempts: list[dict] = []
    try:
        jar, source, present = cookies_from_cdp(profile_dir, connect_port, attempts=attempts)
        login = "SESSDATA" in present
        report = {
            "ok": True, "login": login,
            "login_cookies_present": present, "cookie_count": len(jar),
            "source": source, "attempts": attempts,
            "elapsed_seconds": round(time.monotonic() - started, 2),
        }
        if not login:
            report["needs_action"] = NEEDS_ACTION_MARK
            report["hint"] = HELPER_HINT_PORT + "；" + HELPER_HINT_LOGIN
        return report
    except BiliCCError as exc:
        return {"ok": False, "login": False, "error": str(exc),
                "elapsed_seconds": round(time.monotonic() - started, 2)}


def process_count(image_name: str) -> int:
    if os.name != "nt":
        return 0
    try:
        completed = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {image_name}", "/FO", "CSV", "/NH"],
            capture_output=True, text=True, timeout=15,
        )
        return sum(1 for line in completed.stdout.splitlines() if image_name.lower() in line.lower())
    except Exception:
        return -1


def cookie_db_state(local_appdata: Path, browser: str) -> dict:
    if browser == "edge":
        db = local_appdata / "Microsoft" / "Edge" / "User Data" / "Default" / "Network" / "Cookies"
        state = local_appdata / "Microsoft" / "Edge" / "User Data" / "Local State"
    else:
        db = local_appdata / "Google" / "Chrome" / "User Data" / "Default" / "Network" / "Cookies"
        state = local_appdata / "Google" / "Chrome" / "User Data" / "Local State"
    info = {"cookie_db_exists": db.is_file(), "cookie_db_locked": False, "app_bound_encryption": False}
    if db.is_file():
        try:
            with open(db, "rb"):
                pass
        except OSError:
            info["cookie_db_locked"] = True
    if state.is_file():
        try:
            data = json.loads(state.read_text(encoding="utf-8", errors="replace"))
            info["app_bound_encryption"] = bool(
                (data.get("os_crypt") or {}).get("app_bound_encrypted_key")
            )
        except (OSError, json.JSONDecodeError):
            pass
    return info


def detect_browsers(profile_dir: Path | None = None, connect_port: int | None = None) -> dict:
    """A3：识别 Edge/Chrome 安装与运行状态、锁库与 v20 加密，给出明确提示。"""
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    report: dict = {"ok": True, "browsers": {}, "hints": []}
    for name, candidates, image in (
        ("edge", EDGE_CANDIDATES, "msedge.exe"),
        ("chrome", CHROME_CANDIDATES, "chrome.exe"),
    ):
        exe = find_browser(candidates)
        entry = {"installed": bool(exe), "running_processes": process_count(image)}
        if exe and local != Path(""):
            entry.update(cookie_db_state(local, name))
        report["browsers"][name] = entry
        if entry["running_processes"] > 0 and entry.get("cookie_db_locked"):
            report["hints"].append(
                f"{name}: 浏览器在跑，Cookies 库被独占锁，离线复制不可行；请走 CDP（主 Edge 经 edge-debug-helper.ps1 带调试端口启动，或已登录专用档兜底）。"
            )
        if entry.get("app_bound_encryption"):
            report["hints"].append(
                f"{name}: cookie 为 v20 应用绑定加密，yt-dlp/离线 DPAPI 解密不可行；不要走 cookie 解密路线。"
            )
    dedicated = None
    if profile_dir is not None or connect_port:
        dedicated = check_login(profile_dir, connect_port)
        report["dedicated_login"] = dedicated
        if dedicated.get("login"):
            report["hints"].append("B站登录态可用（CDP 内存读取成功）。")
        else:
            report["hints"].append(
                "B站登录态不可用：运行 edge-debug-helper.ps1 开启主 Edge 调试端口（需确认重启 Edge），"
                "并在 Edge 里确认 B站已登录；方案A兜底需先 bili_cc.py login --profile-dir <专用档> 完成一次性登录。"
            )
    return report


# ---- CLI ----

def emit(data: dict) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def main() -> int:
    parser = argparse.ArgumentParser(description=f"B站 CC 字幕取数 v{VERSION}（CDP 内存取 cookie，纯标准库）")
    parser.add_argument("--version", action="version", version=VERSION)
    sub = parser.add_subparsers(dest="command", required=True)

    fetch = sub.add_parser("fetch", help="取一个视频的字幕（CC→AI→ASR→无字幕）")
    fetch.add_argument("--url", required=True, help="B站视频链接或 BV 号")
    fetch.add_argument("--out", required=True, help="字幕与结果输出目录")
    fetch.add_argument("--profile-dir", help="方案A兜底：专用 Edge 档目录（仅当已存在且已登录时启用）")
    fetch.add_argument("--connect-port", type=int, default=DEFAULT_CDP_PORT,
                       help=f"方案B默认：主 Edge 调试端口（默认 {DEFAULT_CDP_PORT}；0=禁用主端口路径）")
    fetch.add_argument("--prefer", choices=["cc", "ai"], default="cc")
    fetch.add_argument("--timeout", type=float, default=60.0)
    fetch.add_argument("--asr-cmd", help="本地 ASR 命令模板，可含 {url} {out} {bvid}")
    fetch.add_argument("--no-login", action="store_true", help="不取 cookie，验证公开可得性")
    fetch.add_argument("--user-export",
                       help="用户贴的 VCaption 导出字幕路径（.md/.srt，零登录兜底）；默认显式优先")
    fetch.add_argument("--user-export-fallback", action="store_true",
                       help="把用户导出排在 CC/AI（需登录）之后、ASR 之前（默认显式贴时最先）")

    login = sub.add_parser("login", help="方案A：打开专用档窗口，请使用者一次性登录 B站")
    login.add_argument("--profile-dir", required=True)

    check = sub.add_parser("check", help="检查 B站登录态（只报有无，不报值）")
    check.add_argument("--profile-dir")
    check.add_argument("--connect-port", type=int, default=DEFAULT_CDP_PORT,
                       help=f"主 Edge 调试端口（默认 {DEFAULT_CDP_PORT}；0=禁用）")

    detect = sub.add_parser("detect", help="检测 Edge/Chrome 锁库/加密/登录态并给提示")
    detect.add_argument("--profile-dir")
    detect.add_argument("--connect-port", type=int, default=DEFAULT_CDP_PORT,
                        help=f"主 Edge 调试端口（默认 {DEFAULT_CDP_PORT}；0=禁用）")

    args = parser.parse_args()
    if args.command == "fetch":
        result = fetch_subtitle(
            args.url, Path(args.out).expanduser().resolve(),
            profile_dir=Path(args.profile_dir).expanduser().resolve() if args.profile_dir else None,
            connect_port=args.connect_port, prefer=args.prefer,
            timeout=args.timeout, asr_cmd=args.asr_cmd, no_login=args.no_login,
            user_export=args.user_export,
            user_export_priority=not args.user_export_fallback,
        )
        emit(result)
        return 0 if result["ok"] else 1
    if args.command == "login":
        profile = Path(args.profile_dir).expanduser().resolve()
        port = free_port()
        launch_edge(profile, port, headless=False, extra_args=["https://www.bilibili.com"])
        emit({
            "ok": True, "profile_dir": str(profile),
            "next": "已打开专用 Edge 窗口。唯一需要的一步：在该窗口登录 B站（扫码即可），登录完成后关闭窗口。此后每天定时取字幕无需再登录。",
        })
        return 0
    if args.command == "check":
        emit(check_login(
            Path(args.profile_dir).expanduser().resolve() if args.profile_dir else None,
            args.connect_port,
        ))
        return 0
    if args.command == "detect":
        emit(detect_browsers(
            Path(args.profile_dir).expanduser().resolve() if args.profile_dir else None,
            args.connect_port,
        ))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())